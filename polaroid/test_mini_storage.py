"""RK3126 MiniLoader 2.25 storage selection after relocation, simulated I/O only."""
import hashlib
import os
from pathlib import Path
import struct
import unittest

from check_rkbin import FILES
from check_sd_selector import headers, load
from recover_boot_regions import SLOT

BASE = 0x63001000 - 0x3bc
NAND, EMMC, SD = 0x6300ff5c, 0x6300ffa0, 0x6300ffe4


@unittest.skipUnless(os.getenv("RKBIN_INPUTS"), "needs pinned MiniLoader and Unicorn")
class MiniStorage(unittest.TestCase):
    def replay(self, record, emmc=True, sd_error=None, emmc_error=False, tail=bytes(8192),
               card=None, overlay=None, failed=0):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_R3 as R3,
                                       UC_ARM_REG_PC as PC, UC_ARM_REG_SP as SP,
                                       UC_ARM_REG_LR as LR)

        name = "rk312xminiloaderall.bin"
        image = (Path(os.environ["RKBIN_INPUTS"]) / name).read_bytes()
        self.assertEqual(hashlib.sha256(image).hexdigest(), FILES[name])
        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(0x63000000, 0x300000)
        cpu.mem_write(BASE + 0x3bc, image[0x3bc:])
        if overlay:
            cpu.mem_map(0x60000000, SLOT)
        stop = 0x632ff000
        reads = []
        probes = []
        attempts = []
        slots = []

        def word(address):
            return int.from_bytes(cpu.mem_read(address, 4), "little")

        def hook(vm, address, size, context):
            offset = address - BASE
            port = vm.reg_read(R0)
            result = 0
            if offset == 0x9838:  # no NAND on this board
                probes.append("nand")
                result = 1
            elif offset == 0x3f34:  # controller initialization
                probes.append(port)
                result = int((port == 2 and not emmc) or (port == 0 and sd_error == "init"))
            elif offset == 0x3ae8:  # sector read
                sector, count, buf = (vm.reg_read(r) for r in (R1, R2, R3))
                if sector >= 16384:
                    self.assertEqual(port, 0)
                    self.assertIn(count, (4, 642))
                    if count == 642:
                        self.assertEqual(buf, 0x60000000)
                    slots.append(sector)
                    self.assertIsNotNone(card)
                    if overlay:
                        start = (sector - 16384) * 512
                        data = overlay[start:start + count * 512]
                        if count == 642 and start < failed * SLOT:
                            vm.reg_write(R0, 1)
                            vm.reg_write(PC, vm.reg_read(LR))
                            return
                    else:
                        card.seek(sector * 512)
                        data = card.read(count * 512)
                    self.assertEqual(len(data), count * 512)
                    vm.mem_write(buf, data)
                    vm.reg_write(R0, 0)
                    vm.reg_write(PC, vm.reg_read(LR))
                    return
                reads.append((port, sector, count))
                self.assertIn((sector, count), [(64, 4), (8064, 16)])
                result = int(port == 0 and sector == sd_error)
                if port == 2 and sector == 64 and emmc_error:
                    result = 1
                if not result:
                    data = record if port == 0 and sector == 64 else bytes(count * 512)
                    if port == 0 and sector == 8064:
                        data = tail
                    self.assertEqual(len(data), count * 512)
                    vm.mem_write(buf, data)
            elif offset == 0x46bc:  # simulate return to caller without booting
                attempts.append(word(0x63010028))
                result = 0xffffffff
            elif offset == 0x4720 and not overlay:
                self.fail("unexpected LOADER header on diagnostic card")
            elif offset == 0x3b70:
                self.fail("unexpected storage write")
            elif offset not in (0x3c00, 0xcac, 0xce0, 0x8e0, 0xb9be, 0x87e):
                return
            vm.reg_write(R0, result)
            vm.reg_write(PC, vm.reg_read(LR))

        cpu.hook_add(UC_HOOK_CODE, hook)
        cpu.reg_write(SP, stop - 4096)
        for offset in (0xc370, 0xc310):
            cpu.reg_write(LR, stop | 1)
            cpu.emu_start(BASE + offset + 1, stop, count=10000)
            self.assertEqual(cpu.reg_read(PC), stop)
            if offset == 0xc370:
                self.assertEqual(cpu.reg_read(R0), 0)
        self.assertEqual(probes, ["nand", 2, 0])
        chosen = word(0x63010028)
        kind = cpu.reg_read(R0)
        if card is not None:
            # Stop before payload validation or execution. Retry failed sector reads.
            end = BASE + (0x474e if overlay and failed < 4 else 0x4716)
            cpu.reg_write(SP, stop - 8192)
            cpu.emu_start(BASE + 0x46e3, end, count=10000)
            self.assertEqual(cpu.reg_read(PC), end)
            if overlay:
                expected = []
                for i in range(4):
                    start = 16384 + i * 2048
                    expected.append(start)
                    if i == failed:
                        expected.append(start + 4)
                        break
                    expected.extend([start + 4] * 3 + [start + 1024])
                self.assertEqual(slots, expected)
                return bytes(cpu.mem_read(0x60000000, 328604))
            self.assertEqual(slots, list(range(16384, 24576, 1024)))
        cpu.emu_start(BASE + 0xc445, BASE + 0xc462, count=100)
        self.assertEqual(cpu.reg_read(PC), BASE + 0xc462)
        self.assertEqual(attempts, [SD, EMMC] if chosen == SD else [chosen])
        return (chosen, kind, word(EMMC + 4), word(SD + 4), reads)

    @unittest.skipUnless(os.getenv("MINI_CARD"), "needs private board diagnostic file")
    def test_existing_card(self):
        card = Path(os.environ["MINI_CARD"])
        self.assertTrue(card.is_file())
        with card.open("rb") as f:
            f.seek(64 * 512)
            record = f.read(2048)
            f.seek(8064 * 512)
            tail = f.read(8192)
        self.assertEqual(record, headers()[2])
        for error in (False, True):
            with self.subTest(emmc_read_failure=error), card.open("rb") as disk:
                self.assertEqual(self.replay(record, emmc_error=error, tail=tail, card=disk),
                                 (SD, 4, not error, 1, [(2, 64, 4), (2, 8064, 16),
                                                        (0, 64, 4), (0, 8064, 16)]))

    @unittest.skipUnless(os.getenv("SD_SELECTOR") and os.getenv("MINI_CARD"),
                         "needs factory U-Boot and board diagnostic file")
    def test_private_overlay(self):
        path = Path(os.environ["SD_SELECTOR"])
        payload = load(path)
        partition = path.read_bytes()
        card = Path(os.environ["MINI_CARD"])
        self.assertTrue(card.is_file())
        with card.open("rb") as disk:
            disk.seek(64 * 512)
            record = disk.read(2048)
            self.assertEqual(record, headers()[2])
            disk.seek(8064 * 512)
            tail = disk.read(8192)
            disk.seek(16384 * 512)
            self.assertTrue(disk.read(len(partition)) == bytes(len(partition)))
            for failed in range(5):
                with self.subTest(unreadable_copies=failed):
                    data = self.replay(record, tail=tail, card=disk, overlay=partition, failed=failed)
                    self.assertTrue(data == (payload if failed < 4 else bytes(len(payload))))

    def test_selection(self):
        blank, update, boot = headers()
        invalid = bytearray(boot)
        struct.pack_into("<I", invalid, 616, 2)
        for emmc in (True, False):
            for record, error, selected in ((blank, None, False), (update, None, True),
                                            (boot, None, True), (bytes(invalid), None, False),
                                            (boot, "init", False), (boot, 64, False),
                                            (boot, 8064, True)):
                with self.subTest(emmc=emmc, error=error, header=record[:4], mode=record[616]):
                    reads = [(2, 64, 4), (2, 8064, 16)] if emmc else []
                    if error != "init":
                        reads.append((0, 64, 4))
                        if record != blank and error != 64:
                            reads.append((0, 8064, 16))
                    fallback = (EMMC, 2) if emmc else (NAND, 1)
                    device, kind = (SD, 4) if selected else fallback
                    self.assertEqual(self.replay(record, emmc, error),
                                     (device, kind, emmc, selected, reads))
