"""Synthetic fixtures only. No device or vendor files needed."""
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

import check_stock as stock


class LayoutTest(unittest.TestCase):
    def setUp(self):
        self.tree = b"synthetic"
        page = stock.PAGE
        self.image = bytearray(page * 4)
        struct.pack_into("<8s9I", self.image, 0, b"ANDROID!", 40, 0x60408000,
                         2, 0x62000000, 2560, 0x60f00000, 0x60088000, page, 0)
        self.image[2 * page:2 * page + 2] = b"\x1f\x8b"
        self.base = 3 * page
        struct.pack_into("<4s4x3BxI", self.image, self.base, b"RSCE", 1, 1, 1, 2)
        for i, name in enumerate((b"rk-kernel.dtb", b"logo.bmp"), 1):
            struct.pack_into("<4s256sII", self.image, self.base + 512 * i,
                             b"ENTR", name, i + 2, len(self.tree))
        start = self.base + 1536
        self.image[start:start + len(self.tree)] = self.tree

    def test_exact_fit(self):
        result = stock.inspect(self.image, len(self.image), self.tree)
        self.assertEqual(result[2:], (2, stock.PAGE))

    def test_bad_geometry(self):
        for offset in (0, 12, 36, 2 * stock.PAGE, self.base, self.base + 512,
                       self.base + 512 + 260, self.base + 1024 + 264 + 3):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                bad = self.image.copy()
                bad[offset] ^= 1
                stock.inspect(bad, stock.BOOT, self.tree)

    def test_bad_extent_or_reference(self):
        for data, capacity, tree in ((self.image[:-1], stock.BOOT, self.tree),
                                     (self.image, len(self.image) - 1, self.tree),
                                     (self.image, stock.BOOT, b"wrong")):
            with self.assertRaises(ValueError):
                stock.inspect(data, capacity, tree)

    def test_foreign_board(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "other.dtb"
            subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", path],
                           input=b'/dts-v1/; / { compatible = "example,other"; };',
                           check=True)
            with self.assertRaisesRegex(ValueError, "board mismatch"):
                stock.check_board(path.read_bytes())
