"""Run the pinned U-Boot SD setup through the first card command calls."""
from itertools import product
import os
from pathlib import Path
import struct
import unittest

from check_sd_selector import BASE, load

SD = 0x10214000
EMMC = 0x1021C000
CRU = 0x20000000
GRF = 0x20008000
PWREN, CLKDIV, CLKENA, CTYPE, CMD = 4, 8, 16, 24, 44


@unittest.skipUnless(os.getenv("SD_SELECTOR"), "requires private U-Boot and Unicorn")
class StockHostTest(unittest.TestCase):
    def replay(self, failures=()):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R9,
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

        def call(vm, addr, size, _):
            nonlocal attempt_start
            offset = addr - BASE
            if offset == 0xF504:  # Let the original retry loop handle a failed attempt.
                updates = writes.count((SD + CMD, 0x80202000))
                attempts.append((vm.reg_read(UC_ARM_REG_R0), waits.count(1), updates - attempt_start))
                attempt_start = updates
                return
            if offset == 0xE98C:  # stop at CMD8, simulate success for CMD0
                commands.append(tuple(vm.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)))
                if len(commands) == 2:
                    vm.emu_stop()
                    return
            elif offset in (0xF1A4, 0x2B584):
                waits.append(vm.reg_read(UC_ARM_REG_R0))
            vm.reg_write(UC_ARM_REG_R0, int(offset == 0xF3B8))  # interrupt registration
            vm.reg_write(UC_ARM_REG_PC, vm.reg_read(UC_ARM_REG_LR))

        for event, hook in ((UC_HOOK_MEM_READ, read), (UC_HOOK_MEM_WRITE, write)):
            cpu.hook_add(event, hook, begin=0x10139000, end=GRF + 4095)
        for offset in (0xF3B8, 0xF1A4, 0x2B584, 0xE98C, 0xF504):
            cpu.hook_add(UC_HOOK_CODE, call, begin=BASE + offset, end=BASE + offset)
        cpu.emu_start(BASE + 0xF4AC, sentinel, count=150000)
        self.assertEqual(attempts, [(0x1000, 1000 * n, update)
                                    for n, update in enumerate(failures, 1)])
        self.assertEqual([v for a, v in writes if a == SD + PWREN], [0] * (2 + len(failures)))
        self.assertEqual(waits.count(1), 1000 * len(failures))
        delays = [10, 100, 200] * (1 + len(failures))
        if len(failures) == 3:
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), sentinel)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 0x1000)
            self.assertEqual(commands, [])
        else:
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), BASE + 0xE98C)
            self.assertEqual(writes.count((SD + CMD, 0x80202000)) - attempt_start, 3)
            self.assertEqual(commands, [(0, 0x8100, 0), (0, 0x2148, 0x1AA)])
            delays += [500, 1000]
        self.assertEqual([delay for delay in waits if delay != 1], delays)
        return writes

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
