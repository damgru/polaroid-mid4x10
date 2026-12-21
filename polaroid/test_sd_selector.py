"""Verify the legacy SD storage path with optional local U-Boot capture."""
from io import BytesIO
import os
from pathlib import Path
import tempfile
import unittest

from check_sd_selector import audit, check_card, exercise, headers, load


class SelectorTest(unittest.TestCase):
    def test_in_memory_modes(self):
        blank, update, boot = headers()
        self.assertEqual(blank, bytes(2048))
        self.assertEqual([i for i in range(len(boot)) if boot[i] != update[i]], [616])
        self.assertEqual(boot[616], 1)
        self.assertEqual(update[616], 0)

    def test_reject_incomplete_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "short"
            path.write_bytes(bytes(1024))
            with self.assertRaises(ValueError):
                load(path)

    @unittest.skipUnless(os.getenv("SD_SELECTOR"), "requires private U-Boot and Unicorn")
    def test_unknown_mode_loses_sd_data_pins(self):
        payload = load(Path(os.environ["SD_SELECTOR"]))
        boot = headers()[2]
        disk = BytesIO(bytes(8192 * 512 + 512))
        for mode in (2, 256, 0xffffffff):
            card = boot[:616] + mode.to_bytes(4, "little") + boot[620:]
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "UART2"):
                exercise(payload, card, disk=disk, expected=[(0, bytes(512))])
            self.assertEqual(disk.tell(), 0)

    @unittest.skipUnless(os.getenv("SD_SELECTOR"), "requires private U-Boot and Unicorn")
    def test_sd_boot_fifo_reset(self):
        payload = load(Path(os.environ["SD_SELECTOR"]))
        boot = headers()[2]
        for fifo in (("reset", "reset"), ("stuck", "empty"), ("empty", "stuck")):
            with self.subTest(fifo=fifo):
                self.assertEqual(exercise(payload, boot, fifo=fifo),
                                 ("SD", ["SD"], [("SD", 64, 4)], 1, [b"SDCard Boot."]))
        with self.assertRaisesRegex(ValueError, "invalid FIFO"):
            exercise(payload, boot, fifo=("empty", "invalid"))

    @unittest.skipUnless(os.getenv("SD_SELECTOR"), "requires private U-Boot and Unicorn")
    def test_failed_emmc_initialization(self):
        payload = load(Path(os.environ["SD_SELECTOR"]))
        blank, _, boot = headers()
        self.assertEqual(exercise(payload, boot, read_error=True, failed_sectors=2, emmc_init_error=True),
                         (None, ["SD", "eMMC", "descriptor"], [("SD", 64, 4)], 1, [b"SDCard Boot."]))
        disk = BytesIO(bytes(8192 * 512) + blank)
        with self.assertRaisesRegex(ValueError, "no active storage"):
            exercise(payload, blank, emmc_init_error=True, disk=disk, expected=[(0, blank)])
        self.assertEqual(disk.tell(), 0)
        self.assertEqual(exercise(payload, boot, emmc_init_error=True, disk=disk, expected=[(0, blank)]),
                         ("SD", ["SD"], [("SD", 64, 4)], 1, [b"SDCard Boot."]))

    @unittest.skipUnless(os.getenv("SD_SELECTOR"), "requires private U-Boot and Unicorn")
    def test_private_modes_and_readback(self):
        loader = Path(os.environ["SD_SELECTOR"])
        payload = load(loader)
        audit(payload)
        blank, update, boot = headers()
        with self.assertRaisesRegex(ValueError, "unexpected emulator input"):
            exercise(payload[:-4], boot)
        for length in (-1, 5, 1.5, True):
            with self.assertRaisesRegex(ValueError, "invalid failed transfer"):
                exercise(payload, boot, read_error=True, failed_sectors=length)
        with self.assertRaisesRegex(ValueError, "invalid failed transfer"):
            exercise(payload, boot, failed_sectors=1)
        # A single transferred sector has the tag but no boot mode.
        self.assertEqual(exercise(payload, boot, read_error=True, failed_sectors=1),
                         ("eMMC", ["SD", "eMMC"], [("SD", 64, 4), ("eMMC", 64, 4)],
                          2, [b"SDCard Update."]))
        # A completed read of exactly those bytes really selects SD update.
        self.assertEqual(exercise(payload, boot[:512] + blank[512:]),
                         ("SD", ["SD"], [("SD", 64, 4)], 2, [b"SDCard Update."]))
        # Disk data and virtual controller response must agree sector for sector.
        data = bytes(range(256)) * 512
        disk = BytesIO(bytes(8192 * 512) + data)
        exercise(payload, boot, disk=disk, expected=[(0, data)])
        with self.assertRaisesRegex(ValueError, "SD data mismatch"):
            exercise(payload, boot, disk=disk, expected=[(0, data[:-1] + b"x")])
        with self.assertRaisesRegex(ValueError, "short simulated SD read"):
            exercise(payload, boot, disk=disk, expected=[(1, data)])
        disk.seek(64 * 512)
        disk.write(update)
        with self.assertRaisesRegex(ValueError, "blank loader area"):
            check_card(loader, disk, blank, blank, blank)
