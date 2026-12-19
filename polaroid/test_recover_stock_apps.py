import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from recover_stock_apps import classify, merge, recover


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.one = b"A" * 512
        self.two = b"B" * 512
        self.lost = b"!RR!" + bytes(508)
        self.good = self.one + self.two + b"tail"
        self.digest = hashlib.sha256(self.good).hexdigest()

    def test_complementary_holes_and_short_file_tail(self):
        first = self.lost + self.two + b"tail"
        other = self.one + self.lost + b"tail"
        self.assertEqual(merge(first, other, 1, self.digest), (self.good, [0]))

    def test_no_guessing(self):
        first = self.lost + self.two + b"tail"
        for other, reason in ((first, "both copies"), (self.good[:-1], "truncated"),
                              (self.good[:-1] + b"!", "unmarked data"),
                              (self.two + self.two + b"tail", "unexpected reconstructed")):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                merge(first, other, 1, self.digest)
        with self.assertRaisesRegex(ValueError, "damage count"):
            merge(first, self.good, 2, self.digest)

    @patch("recover_stock_apps.debugfs")
    def test_allocation_requires_a_definite_answer(self, debug):
        debug.side_effect = [b"Block 2 marked in use", b"Block 3 not in use", b""]
        self.assertEqual(classify(None, {16, 17, 24}), {2})
        with self.assertRaisesRegex(ValueError, "bitmap"):
            classify(None, {16})

    def test_cannot_overwrite_or_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "sample"
            image.write_bytes(b"synthetic")
            with patch("recover_stock_apps.SYSTEM_BYTES", image.stat().st_size):
                with self.assertRaises(FileExistsError):
                    recover(image, Path(tmp), None)
                with self.assertRaisesRegex(ValueError, "outside"):
                    recover(image, Path(__file__).resolve().parent / "private", None)
            self.assertEqual(image.read_bytes(), b"synthetic")
