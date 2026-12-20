"""Synthetic stock debugfs rows, inclusive end addresses."""
import unittest

from check_memblock import compare, ranges


class MemblockTest(unittest.TestCase):
    memory = "   0: 0x60000000..0x9fffffff\n"
    reserved = "   0: 0x65600000..0x6561407f\n   1: 0x65bf0000..0x65d492eb\n"

    def test_exact(self):
        compare(self.memory, self.reserved, 0x65600000, 82048, 0x65bf0000, 1413868)

    def test_other_layout(self):
        for old, new in (("656", "654"), ("65d492eb", "65d492ec"), ("6561407f", "65613fff"),
                         ("65bf0000", "62000000"), ("65d492eb", "afffffff")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                compare(self.memory, self.reserved.replace(old, new), 0x65600000, 82048, 0x65bf0000, 1413868)
        with self.assertRaises(ValueError):
            compare(self.memory, self.reserved, 0x65600000, 82048, 0x65bf0000, 2762 * 512)

    def test_invalid(self):
        for text in ("unavailable", "1: 0x0..0x1", "0: 0x2..0x1", "0: 0x1..0x2\n1: 0x2..0x3"):
            with self.assertRaises(ValueError):
                ranges(text)
