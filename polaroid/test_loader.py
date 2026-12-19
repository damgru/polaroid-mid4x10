"""Private RockUSB sample comparison and negative controls."""
import os
from pathlib import Path
import struct
import unittest

from check_loader import SIZE, audit, check_superblock, compare_gap, lba
from recover_boot_regions import check_layout
from test_recover_boot_regions import layout


class LoaderTest(unittest.TestCase):
    def test_logical_offsets(self):
        parts = check_layout(layout())
        self.assertEqual([lba(parts, name) for name in (b"boot", b"recovery", b"system")],
                         [81920, 106496, 606208])
        for offset in (-4096, 1, 2**31):
            with self.assertRaises(ValueError):
                lba(parts, b"system", offset)

    def test_mount_fields_only(self):
        original = bytearray(SIZE)
        struct.pack_into("<HH", original, 1024 + 56, 0xef53, 3)
        sample = bytearray(original)
        for i in (44, 47, 52, 53, 136, 199, 376, 383):
            sample[1024+i] ^= 1
        self.assertTrue(check_superblock(sample, original))
        for i in (43, 48, 51, 54, 56, 58, 104, 135, 200, 375, 384):
            altered = bytearray(sample)
            altered[1024+i] ^= 1
            with self.assertRaises(ValueError):
                check_superblock(altered, original)

    def test_only_known_gaps(self):
        for start in (0, 2048):
            sample = bytearray(SIZE)
            for i in range(start, start + 2048, 512):
                sample[i:i+4] = b"!RR!"
            self.assertEqual(compare_gap(sample, bytes(SIZE), start), 4)
            with self.assertRaises(ValueError):
                compare_gap(sample, bytes(SIZE), 2048 - start)
            sample[2048 - start] ^= 1
            with self.assertRaises(ValueError):
                compare_gap(sample, bytes(SIZE), start)

    @unittest.skipUnless(all(os.getenv(k) for k in ("LOADER_SAMPLES", "LOADER_REFERENCE", "LOADER_SYSTEM")),
                         "requires private RockUSB samples")
    def test_private(self):
        audit(*(Path(os.environ[k]) for k in ("LOADER_SAMPLES", "LOADER_REFERENCE", "LOADER_SYSTEM")))
