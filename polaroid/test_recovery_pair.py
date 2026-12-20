"""Synthetic legacy image pairs. No firmware or device required."""
import hashlib
import unittest

from check_recovery_pair import compare, declarations
from test_check_stock import synthetic_layout


class PairTest(unittest.TestCase):
    def setUp(self):
        boot, self.tree, _ = synthetic_layout()
        self.boot, self.recovery = bytes(boot), bytes(boot)
        size = len(boot)
        digest = hashlib.sha1(boot, usedforsecurity=False).hexdigest()
        self.script = (f"if ! applypatch -c MTD:recovery:{size}:{digest}; then\n"
                       f"  applypatch -b /system/etc/recovery-resource.dat MTD:boot:{size}:{digest}"
                       f" MTD:recovery {digest} {size} {digest}:/system/recovery-from-boot.p"
                       " && log ok\nfi\n").encode()

    def test_partition_tail_excluded(self):
        result = compare(self.script, self.boot + b"tail", self.recovery, self.tree)
        self.assertEqual(result, [(len(self.boot), True), (len(self.recovery), True)])

    def test_active_padding_matters(self):
        changed = self.boot[:-1] + b"X"
        for boot, recovery, expected in ((changed, self.recovery, [False, True]),
                                         (self.boot, changed, [True, False])):
            results = compare(self.script, boot, recovery, self.tree)
            self.assertEqual([match for _, match in results], expected)

    def test_reject_bad_length_or_duplicate(self):
        size = str(len(self.boot)).encode()
        with self.assertRaisesRegex(ValueError, "length"):
            compare(self.script.replace(size, b"1"), self.boot, self.recovery, self.tree)
        with self.assertRaisesRegex(ValueError, "conflicting"):
            declarations(self.script.replace(size, b"1", 1))
        with self.assertRaises(ValueError):
            declarations(self.script * 2)
