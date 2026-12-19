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
    def test_private_modes_and_readback(self):
        loader = Path(os.environ["SD_SELECTOR"])
        payload = load(loader)
        audit(payload)
        blank, update, boot = headers()
        with self.assertRaisesRegex(ValueError, "unexpected emulator input"):
            exercise(payload[:-4], boot)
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
