"""Run the pinned U-Boot SD setup through SDHC selection and block reads."""
from itertools import product
import os
from pathlib import Path
import struct
import unittest

from check_sd_selector import BASE, load
from check_stock import BLOCK, BOOT
from recover_boot_regions import FW_BASE
from sd_guard import guard_layout

SD = 0x10214000
EMMC = 0x1021C000
CRU = 0x20000000
GRF = 0x20008000
PWREN, CLKDIV, CLKENA, CTYPE, CMD = 4, 8, 16, 24, 44


@unittest.skipUnless(os.getenv("SD_SELECTOR"), "requires private U-Boot and Unicorn")
class StockHostTest(unittest.TestCase):
    def replay(self, failures=(), *, ocr=None, busy=0, identify=True, disk=None, four_bit=True):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R9,
                                       UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR)

        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(BASE, 0x100000)
        cpu.mem_write(BASE, load(Path(os.environ["SD_SELECTOR"])))
        for page in (0x10139000, 0x1013A000, SD, EMMC, CRU, GRF):
            cpu.mem_map(page, 4096)

        def put(address, value):
            cpu.mem_write(address, struct.pack("<I", value))

        put(GRF + 0x300, 0x3136)
        cpu.reg_write(UC_ARM_REG_R9, BASE + 0x90000)
        put(BASE + 0x90014, 594000000)  # Assumed GPLL in U-Boot global data.
        cpu.reg_write(UC_ARM_REG_SP, BASE + 0xff000)
        cpu.reg_write(UC_ARM_REG_R0, 0)  # SD controller index.
        writes, commands, waits = [], [], []
        attempts = []
        attempt_start = 0
        sentinel = BASE + 0xffff0
        cpu.reg_write(UC_ARM_REG_LR, sentinel)

        def write(vm, access, addr, size, value, _):
            self.assertEqual(size, 4)
            self.assertFalse(EMMC <= addr < EMMC + 4096)
            writes.append((addr, value))

        def read(vm, access, addr, size, value, _):
            self.assertEqual(size, 4)
            if addr in (SD + 0x48, EMMC + 0x48):
                put(addr, 4)  # FIFO empty
            elif addr == SD:
                put(addr, 0)  # reset completed
            elif addr == SD + CMD:
                updates = writes.count((addr, 0x80202000)) - attempt_start
                if len(attempts) >= len(failures) or updates != failures[len(attempts)]:
                    put(addr, 0)  # clear START on successful clock update
            elif addr == CRU + 0x70:
                # CRU uses masked writes. Rebuild the low half for reads.
                reg = 0
                for target, data in writes:
                    if target == addr:
                        mask = data >> 16
                        reg = (reg & ~mask) | (data & mask)
                put(addr, reg)
            else:
                self.assertIn(addr, (GRF + 0x300, 0x1013A000, 0x1013982C))

        # Exercise both retry wrappers. Only the single transfer is simulated.
        prefix = [(0, 0x8100, 0), (0, 0x2148, 0x1AA)] + [(0, 0x2045, 0)] * 3
        poll = [(0, 0x2177, 0), (0, 0x2069, 0x40FF8000)]

        messages, reads = [], []
        sectors = 31116288
        rca = 0x12340000
        scr = bytes([2, 5 if four_bit else 1, 0x80]) + bytes(5)
        # The controller supplies long replies least significant word first.
        # CSD v2 stores capacity in units of 1024 sectors.
        csd = (0x400E0032 << 96) | (0x5B590000 << 64) | ((sectors // 1024 - 1) << 48)

        def data_buffer(vm, block_size):
            block, length, ptr = struct.unpack("<3I", vm.mem_read(vm.reg_read(UC_ARM_REG_SP), 12))
            self.assertEqual(block, block_size)
            self.assertTrue(block <= length <= block * 128 and length % block == 0)
            return ptr, length

        def transfer(vm):
            command = tuple(vm.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
            commands.append(command)
            # Stop at CMD8 for the clock tests or at CMD2 before reading a CID.
            if disk is None and command == (prefix[1] if ocr is None else (0, 0x21C2, 0)):
                vm.emu_stop()
                return
            status = 0
            response = vm.reg_read(UC_ARM_REG_R3)
            if command == prefix[1]:
                put(response, 0x1AA)
            elif command == prefix[2]:
                status = 0x20  # CMD5 response timeout on a memory-only card
            elif command == poll[0]:
                put(response, 0x20)  # APP_CMD
            elif command == poll[1]:
                count = (len(commands) - len(prefix)) // 2
                put(response, ocr & 0x7FFFFFFF if count <= busy else ocr)
            elif command == prefix[0]:
                pass
            else:
                self.assertIsNotNone(disk)
                host, flags, arg = command
                self.assertEqual(host, 0)
                if flags == 0x21C2:  # Synthetic CID
                    vm.mem_write(response, bytes(16))
                elif flags == 0x2143:
                    put(response, rca | 0x500)
                elif flags == 0x21C9:
                    vm.mem_write(response, csd.to_bytes(16, "little"))
                else:
                    put(response, 0x920 if flags == 0x2177 else 0x900)
                    if flags in (0x2373, 0x2346):
                        # SCR width varies. No high-speed function.
                        data = scr if flags == 0x2373 else bytes(64)
                        ptr, length = data_buffer(vm, len(data))
                        self.assertEqual(length, len(data))
                        vm.mem_write(ptr, data)
                    elif flags in (0x2351, 0x2352):
                        ptr, length = data_buffer(vm, BLOCK)
                        self.assertEqual(flags, 0x2351 if length == BLOCK else 0x2352)
                        self.assertLessEqual(arg + length // BLOCK, sectors)
                        disk.seek(arg * BLOCK)
                        data = disk.read(length)
                        self.assertEqual(len(data), length)
                        reads.append((arg, length // BLOCK))
                        vm.mem_write(ptr, data)
                    else:
                        self.assertIn(flags, (0x12147, 0x2150, 0x216A, 0x2177, 0x2146, 0x1414C))
            vm.reg_write(UC_ARM_REG_R0, status)
            vm.reg_write(UC_ARM_REG_PC, vm.reg_read(UC_ARM_REG_LR))

        def call(vm, addr, size, _):
            nonlocal attempt_start
            offset = addr - BASE
            if offset == 0xDCD0:
                return transfer(vm)
            if offset == 0x1BE94:
                messages.append(bytes(vm.mem_read(vm.reg_read(UC_ARM_REG_R0), 32)).split(b"\0")[0].strip())
            if offset == 0xD2DC and disk is not None:
                return
            if offset == 0xD2DC:  # negotiation exits without requesting CID
                vm.emu_stop()
                return
            if offset == 0xF504:  # Let the original retry loop handle a failed attempt.
                updates = writes.count((SD + CMD, 0x80202000))
                attempts.append((vm.reg_read(UC_ARM_REG_R0), waits.count(1), updates - attempt_start))
                attempt_start = updates
                return
            if offset in (0xF1A4, 0x2B584):
                waits.append(vm.reg_read(UC_ARM_REG_R0))
            vm.reg_write(UC_ARM_REG_R0, int(offset == 0xF3B8))  # interrupt registration
            vm.reg_write(UC_ARM_REG_PC, vm.reg_read(UC_ARM_REG_LR))

        for event, hook in ((UC_HOOK_MEM_READ, read), (UC_HOOK_MEM_WRITE, write)):
            cpu.hook_add(event, hook, begin=0x10139000, end=GRF + 4095)
        for offset in (0xF3B8, 0xF1A4, 0x2B584, 0xF504, 0xDCD0, 0xD2DC, 0x1BE94, 0x10970):
            cpu.hook_add(UC_HOOK_CODE, call, begin=BASE + offset, end=BASE + offset)
        if disk is not None:
            # Run the outer board callback. Only individual card transfers,
            # flash information, console, interrupts and delays are stubbed.
            def invoke(offset, args=(), result=0):
                for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
                    cpu.reg_write(reg, value)
                cpu.reg_write(UC_ARM_REG_LR, sentinel)
                cpu.emu_start(BASE + offset, sentinel, count=150000)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), sentinel)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), result)

            invoke(0x13970)
            self.assertEqual(messages, [b"SDCard Boot.", b"storage init OK!"])
            self.assertEqual(attempts, [(0, 0, 6)])
            self.assertEqual([v for a, v in writes if a == SD + PWREN], [0, 0])
            self.assertEqual([v for a, v in writes if a == SD + CTYPE], [0, 0, 1] if four_bit else [0, 0])
            switch = [(0x2177, rca), (0x2146, 2), (0x2177, rca), (0x2373, 0)]
            self.assertEqual(commands, prefix + poll + [(0, flags, arg) for flags, arg in (
                (0x21C2, 0), (0x2143, 0), (0x21C9, rca), (0x12147, rca), (0x2150, BLOCK),
                (0x2177, rca), (0x216A, 0), (0x2177, rca), (0x2373, 0),
                *(switch if four_bit else []), (0x2346, 0xFFFFF1), (0x2352, 64), (0x1414C, 0))])
            invoke(0x10A80, result=4)  # Selected driver, independent of the printed message.
            invoke(0x10B1C, result=0)  # Not an update card.
            self.assertEqual(reads, [(64, 4)])
            dest = BASE + 0xB0000
            # Check every boot block using the firmware-relative read entry.
            ranges = [(0, 1), (606208, 4), (sectors - FW_BASE - 1, 1)]
            ranges.extend((81920 + off, 128) for off in range(0, BOOT // BLOCK, 128))
            for sector, count in ranges:
                lba = FW_BASE + sector
                disk.seek(lba * BLOCK)
                expected = disk.read(count * BLOCK)
                cpu.mem_write(dest, bytes([0xA5]) * len(expected))
                invoke(0xF810, (0, sector, dest, count))
                self.assertEqual(reads[-1], (lba, count))
                self.assertTrue(cpu.mem_read(dest, len(expected)) == expected)
            self.assertEqual(len(reads), 1 + len(ranges))
            before = len(commands)
            for lba, count in ((sectors, 1), (sectors - 1, 2), (64, 0)):
                invoke(0xEB2C, (0, lba, count, dest), result=4)
            self.assertEqual(len(commands), before)
            return

        cpu.emu_start(BASE + 0xF4AC, sentinel, count=150000)
        self.assertEqual(attempts, [(0x1000, 1000 * n, update)
                                    for n, update in enumerate(failures, 1)])
        self.assertEqual([v for a, v in writes if a == SD + PWREN], [0] * (2 + len(failures)))
        self.assertEqual(waits.count(1), 1000 * len(failures))
        delays = [10, 100, 200] * (1 + len(failures))
        if ocr is not None:
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), BASE + (0xDCD0 if identify else 0xD2DC))
            expected = prefix + poll * min(1020, busy + 1)
            if identify:
                expected.append((0, 0x21C2, 0))
            self.assertEqual(commands, expected)
            delays += [500, 1000]
        elif len(failures) == 3:
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), sentinel)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 0x1000)
            self.assertEqual(commands, [])
        else:
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), BASE + 0xDCD0)
            self.assertEqual(writes.count((SD + CMD, 0x80202000)) - attempt_start, 3)
            self.assertEqual(commands, prefix[:2])
            delays += [500, 1000]
        self.assertEqual([delay for delay in waits if delay != 1], delays)
        return writes

    @unittest.skipUnless(os.getenv("SD_HOST_IMAGE"), "requires private SDHC image")
    def test_board_sdhc(self):
        image = Path(os.environ["SD_HOST_IMAGE"])
        self.assertTrue(image.is_file() and not image.is_symlink())
        self.assertEqual(image.stat().st_size, 31116288 * BLOCK)
        self.assertEqual(tuple(guard_layout(image)["sd_extents"][:2]), (FW_BASE + 81920, BOOT // BLOCK))
        with image.open("rb") as disk:
            for wide in (False, True):
                with self.subTest(four_bit=wide):
                    self.replay(ocr=0xC0FF8000, disk=disk, four_bit=wide)

    def test_sd_setup(self):
        writes = self.replay()
        self.assertEqual([v for a, v in writes if a == CRU + 0x70],
                         [0xC00040, 0x3F000B, 0xC00040, 0xC00040, 0x3F003D])
        self.assertEqual([(a - SD, v) for a, v in writes if a - SD in (CTYPE, CLKENA, CLKDIV, CMD)],
                         [(CTYPE, 0), (CTYPE, 0), (CLKENA, 0), (CMD, 0x80202000),
                          (CLKDIV, 24), (CMD, 0x80202000), (CLKENA, 1), (CMD, 0x80202000)])

    def test_clock_update_timeout(self):
        # Each failed attempt can stall at clock disable, divider update
        # or re-enable. With fewer than three stalls the next attempt succeeds.
        for count in (1, 2, 3):
            for failures in product((1, 2, 3), repeat=count):
                with self.subTest(failures=failures):
                    self.replay(failures)

    def test_sd_ocr(self):
        for ready in (0xC0FF8000, 0x80FF8000):
            for extra in (0, 0x80):
                with self.subTest(ready=ready, extra=extra):
                    self.replay(ocr=ready | extra, busy=2)
        # A narrower voltage window still overlaps the request.
        self.replay(ocr=0xC0FF0000, identify=False)
        self.replay(ocr=0xC0FF8000, busy=1019)
        self.replay(ocr=0xC0FF8000, busy=1020, identify=False)
