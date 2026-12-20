"""Private loader tests use only the pinned code and locally supplied trees."""
import os
from pathlib import Path
import struct
import unittest

from check_fdt_relocation import relocate
from check_sd_selector import load
from qemu_early import early
from qemu_external import INITRD


class RelocationTest(unittest.TestCase):
    def test_requires_explicit_fixups(self):
        with self.assertRaisesRegex(ValueError, "rockchip-fixups"):
            early(Path("unused"), loader_fdt=Path("unused"))

    def test_unrecognized_code(self):
        with self.assertRaisesRegex(ValueError, "unsupported loader"):
            relocate(bytes(4096), bytes(64))


@unittest.skipUnless(os.getenv("SD_SELECTOR") and os.getenv("STOCK_DTB"),
                     "requires private U-Boot, stock tree and Unicorn")
class StockTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = load(Path(os.environ["SD_SELECTOR"]))
        cls.tree = Path(os.environ["STOCK_DTB"]).read_bytes()

    def test_nominal_and_lower_stack(self):
        self.assertEqual(len(self.tree), 79866)
        for sp, expected in ((0x65626800, 0x65600000), (0x656267f8, 0x65400000)):
            address, rd, tree = relocate(self.code, self.tree, stack=sp)
            self.assertEqual((address, rd), (expected, INITRD))
            self.assertEqual(tree, self.tree[:4] + struct.pack(">I", 92154) +
                             self.tree[8:] + bytes(12288))

    def test_moved_boot_and_recovery(self):
        for sectors, expected in ((2762, 0x655ce000), (5596, 0x6546b000)):
            address, rd, _ = relocate(self.code, self.tree, move=True, ramdisk_size=sectors * 512)
            self.assertEqual((address, rd), (0x65400000, expected))

    def test_bad_tree(self):
        with self.assertRaisesRegex(ValueError, "invalid FDT"):
            relocate(self.code, self.tree[:-1])


if __name__ == "__main__":
    unittest.main()
