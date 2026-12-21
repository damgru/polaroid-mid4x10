"""RK3126 MiniLoader 2.25 storage selection after relocation, simulated I/O only."""
import os
from pathlib import Path
import struct
import unittest

from check_mini_storage import EMMC, NAND, SD, replay
from check_sd_selector import headers, load


@unittest.skipUnless(os.getenv("RKBIN_INPUTS"), "needs pinned MiniLoader and Unicorn")
class MiniStorage(unittest.TestCase):
    def replay(self, record, **kwargs):
        return replay(Path(os.environ["RKBIN_INPUTS"]), record, **kwargs)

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
                    self.assertTrue(data == (payload if failed < 4 else None))

    def test_transfer_requires_verified_storage(self):
        from io import BytesIO
        for stored, failed in ((False, 0), (True, 4)):
            with self.assertRaisesRegex(ValueError, "readable stored copy"):
                self.replay(headers()[2], card=BytesIO(), stored=stored, failed=failed, transfer=True)
        with self.assertRaisesRegex(ValueError, "complete U-Boot partition"):
            self.replay(headers()[2], card=BytesIO(), stored=True, transfer=True)

    @unittest.skipUnless(os.getenv("RK_SD_DIAGNOSTIC"), "needs populated private SD file")
    def test_live_last_copy(self):
        from stock_clocks import configure
        from stock_relocation import exercise
        from unicorn.arm_const import UC_ARM_REG_CPSR

        observed = []

        def continue_reset(cpu, code):
            observed.append(cpu.reg_read(UC_ARM_REG_CPSR) & 255)
            self.assertIs(configure(cpu), cpu)
            self.assertIs(exercise(cpu, code, 0x33313044, single_bank=True, live_mini=True), cpu)
            with self.assertRaisesRegex(ValueError, "clock setup entry"):
                configure(cpu)

        path = Path(os.environ["RK_SD_DIAGNOSTIC"])
        self.assertTrue(path.is_file() and not path.is_symlink())
        with path.open("rb") as card:
            card.seek(64 * 512)
            self.replay(card.read(2048), card=card, stored=True, failed=3, emmc=False,
                        transfer=True, on_reset=continue_reset)
        self.assertEqual(observed, [0xd3])

    @unittest.skipUnless(os.getenv("RK_SD_DIAGNOSTIC"), "needs populated private SD file")
    def test_dispatch_requires_sd_descriptor(self):
        path = Path(os.environ["RK_SD_DIAGNOSTIC"])
        self.assertTrue(path.is_file() and not path.is_symlink())
        blank, _, boot = headers()
        seen = []

        def observe(cpu, code):
            seen.append(int.from_bytes(cpu.mem_read(0x63010040, 4), "little"))

        with path.open("rb") as card:
            for record, options in ((blank, {}), (boot, dict(sd_error="init")),
                                    (boot, dict(sd_error="init", emmc_fault="command"))):
                with self.subTest(options=options), self.assertRaisesRegex(ValueError, "missing MiniLoader SD"):
                    self.replay(record, card=card, stored=True, transfer=True, on_reset=observe, **options)
            self.assertEqual(seen, [])
            self.replay(boot, card=card, stored=True, transfer=True, on_reset=observe)
            self.assertEqual(seen, [4])

    def test_controller_timeout(self):
        blank, _, boot = headers()
        for fault in ("command", "response"):
            with self.subTest(fault=fault):
                self.assertEqual(self.replay(boot, emmc_fault=fault),
                                 (SD, 4, 0, 1, [(0, 64, 4), (0, 8064, 16)]))
                self.assertEqual(self.replay(blank, emmc_fault=fault),
                                 (NAND, 1, 0, 0, [(0, 64, 4)]))
                self.assertEqual(self.replay(boot, emmc_fault=fault, sd_error="init"),
                                 (NAND, 1, 0, 0, []))
        for bad in (dict(emmc_fault="other"), dict(emmc_fault="command", emmc=False),
                    dict(emmc_fault="response", emmc_error=True)):
            with self.assertRaisesRegex(ValueError, "eMMC fault"):
                self.replay(boot, **bad)

    @unittest.skipUnless(os.getenv("RK_SD_DIAGNOSTIC"), "needs populated private SD file")
    def test_controller_timeout_last_copy(self):
        path = Path(os.environ["RK_SD_DIAGNOSTIC"])
        self.assertTrue(path.is_file() and not path.is_symlink())
        for fault in ("command", "response"):
            with self.subTest(fault=fault), path.open("rb") as card:
                card.seek(64 * 512)
                seen = []
                payload = self.replay(card.read(2048), emmc_fault=fault, card=card, stored=True,
                                      failed=3, transfer=True, on_reset=lambda cpu, code: seen.append(code))
                self.assertEqual(len(payload), 328604)
                self.assertEqual(seen, [payload])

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
                    self.assertEqual(self.replay(record, emmc=emmc, sd_error=error),
                                     (device, kind, emmc, selected, reads))
