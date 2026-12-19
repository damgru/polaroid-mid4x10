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


class ResourceRecoveryTests(unittest.TestCase):
    def test_require_every_sector_marker(self):
        from recover_stock_apps import damaged_table, TABLE_BYTES
        damaged = (b"!RR!" + bytes(508)) * 4
        damaged_table(damaged, 0)
        for pos in range(0, TABLE_BYTES, 512):
            with self.subTest(pos=pos), self.assertRaisesRegex(ValueError, "resource damage"):
                damaged_table(damaged[:pos] + bytes(512) + damaged[pos + 512:], 0)

    def test_reject_different_versions(self):
        from recover_stock_apps import gms_resources, latin_resources
        for repair in (gms_resources, latin_resources):
            with self.assertRaisesRegex(ValueError, "length"):
                repair(b"short")

    @unittest.skipUnless(os.getenv("LATIN_PRIMARY"), "private stock keyboard APK")
    def test_verified_keyboard_and_unrelated_damage(self):
        from recover_stock_apps import LATIN_OFFSET, TABLE_BYTES, latin_resources
        data = Path(os.environ["LATIN_PRIMARY"]).read_bytes()
        restored = latin_resources(data)
        end = LATIN_OFFSET + TABLE_BYTES
        self.assertTrue(restored[:LATIN_OFFSET] == data[:LATIN_OFFSET] and restored[end:] == data[end:])
        self.assertNotIn(b"!RR!", restored)
        with self.assertRaisesRegex(ValueError, "unexpected LatinIME APK"):
            latin_resources(b"?" + data[1:])
        with self.assertRaisesRegex(ValueError, "resource damage"):
            latin_resources(restored)

    @unittest.skipUnless(os.getenv("GMS_PRIMARY"), "private stock GmsCore APK")
    def test_repair_only_resources_and_reject_bad_reference(self):
        import zipfile
        from recover_stock_apps import GMS_RESOURCES, TABLE_BYTES, gms_resources
        data = Path(os.environ["GMS_PRIMARY"]).read_bytes()
        restored = gms_resources(data)
        ca, nb = GMS_RESOURCES
        self.assertTrue(data[:ca] == restored[:ca])
        self.assertTrue(data[ca + TABLE_BYTES:nb] == restored[ca + TABLE_BYTES:nb])
        self.assertTrue(data[nb + TABLE_BYTES:] == restored[nb + TABLE_BYTES:])
        self.assertEqual(data.count(b"!RR!") - restored.count(b"!RR!"), 8)
        damaged = bytearray(data)
        damaged[nb + 404 * 4 + 12] ^= 1
        with self.assertRaises(zipfile.BadZipFile):
            gms_resources(damaged)
        with self.assertRaisesRegex(ValueError, "resource damage"):
            gms_resources(restored)
