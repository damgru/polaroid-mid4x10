import unittest

from check_stock import BOOT, PAGE
from pack_probe import pack, reproduce
from test_check_stock import synthetic_layout


class ContainerTest(unittest.TestCase):
    def setUp(self):
        image, self.tree, base = synthetic_layout()
        self.kernel = b"K" * (PAGE + 1)
        self.ramdisk = b"\x1f\x8b" + bytes(PAGE - 2)
        self.second = image[base:base + 2560]
        self.image = pack(self.kernel, self.ramdisk, self.second, BOOT)

    def test_round_trip(self):
        self.assertEqual(len(self.image), 5 * PAGE)
        self.assertEqual(reproduce(self.image + bytes(PAGE), BOOT, self.tree),
                         (self.kernel, self.second))

    def test_corruption(self):
        for index in (576, PAGE, 3 * PAGE - 1, 3 * PAGE + 3, 5 * PAGE - 1):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "round trip"):
                bad = bytearray(self.image)
                bad[index] ^= 1
                reproduce(bad, BOOT, self.tree)

    def test_capacity(self):
        with self.assertRaises(ValueError):
            pack(self.kernel, self.ramdisk, self.second, len(self.image) - 1)
