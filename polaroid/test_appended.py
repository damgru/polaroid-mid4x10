"""Private incremental-build checks for the compressed ARM probe."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import unittest

from check_appended import check, handoff, symbols


@unittest.skipUnless(os.getenv("APPENDED_BUILD"), "requires single-core ARM appended build")
class AppendedProbeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["APPENDED_BUILD"])
        cls.tree = (cls.root / "rk3126-midb147pce51-probe.dtb").read_bytes()
        cls.archive = (cls.root / "usr/initramfs_inc_data").read_bytes()
        cls.boot = cls.root / "arch/arm/boot"
        cls.syms = symbols(cls.boot / "compressed/vmlinux")
        cls.size = (cls.boot / "Image").stat().st_size

    def test_both_paths(self):
        with redirect_stdout(io.StringIO()):
            blob = check(self.root, self.archive, self.tree)
            low = handoff(0x60408000, blob, self.syms, self.size)
            high = handoff(0x62000000, blob, self.syms, self.size)
        self.assertGreater(low, 0x60408000 + self.syms["_edata"])
        self.assertEqual(high, 0x62000000 + self.syms["_edata"])

    def test_bad_tree(self):
        with self.assertRaisesRegex(ValueError, "board tree"):
            check(self.root, self.archive, self.tree[:-1])

    def test_bad_pid1(self):
        with self.assertRaisesRegex(ValueError, "archive mismatch"):
            check(self.root, self.archive[:-1] + b"X", self.tree)

    def test_missing_magic(self):
        bad = (self.boot / "zImage").read_bytes() + bytes(len(self.tree))
        with self.assertRaisesRegex(ValueError, "missing or unaligned"):
            handoff(0x60408000, bad, self.syms, self.size)
