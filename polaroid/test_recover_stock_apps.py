import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from recover_stock_apps import GMS_LENGTH, GMS_OFFSET, GMS_SIZE, classify, gms_fragment, merge, recover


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

    def test_fragment_rejects_bad_inputs(self):
        with self.assertRaisesRegex(ValueError, "length"):
            gms_fragment(self.one, self.one)
        with patch("recover_stock_apps.GMS_LENGTH", 1024), patch("recover_stock_apps.GMS_OFFSET", 512):
            with self.assertRaisesRegex(ValueError, "unmarked"):
                gms_fragment(self.one + self.lost, self.two + self.two)
            with self.assertRaisesRegex(ValueError, "damage"):
                gms_fragment(self.one + self.lost, self.one + self.lost)
            with self.assertRaisesRegex(ValueError, "different GmsCore"):
                gms_fragment(self.one + self.lost, self.one + self.two)

    @unittest.skipUnless(os.getenv("GMS_PRIMARY") and os.getenv("GMS_CAPTURE"), "private stock copies")
    def test_partial_dex_repair(self):
        primary = Path(os.environ["GMS_PRIMARY"]).read_bytes()
        donor = Path(os.environ["GMS_CAPTURE"]).read_bytes()[:GMS_LENGTH]
        result = gms_fragment(primary, donor)
        end = GMS_OFFSET + GMS_SIZE
        self.assertTrue(result[:GMS_OFFSET] == primary[:GMS_OFFSET] and result[end:] == primary[end:])
        self.assertTrue(result[GMS_OFFSET:end] == donor[GMS_OFFSET:end])
        self.assertEqual(primary.count(b"!RR!") - result.count(b"!RR!"), 4)
