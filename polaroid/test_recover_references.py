"""Use synthetic marker data by default. Local stock tests never contact a device."""
import os
from pathlib import Path
import tempfile
import unittest

from recover_references import REFERENCES, Reference, digest, recover, repair
from recover_stock_apps import debugfs


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.body = b"A" * 2048 + b"B" * 1024 + b"C" * 2048
        self.donor = b"prefix" + self.body
        self.lost = b"A" * 2048 + (b"!RR!" + bytes(508)) * 2 + b"C" * 2048
        self.spec = self.reference(self.donor)

    def reference(self, donor):
        return Reference("fixture", 0, len(self.body), digest(donor), digest(self.body),
                         ((2048, 2054, 2),))

    def test_unaligned_donor_and_unchanged_source(self):
        self.assertEqual(repair(self.spec, self.lost, self.donor), self.body)
        self.assertEqual(self.lost.count(b"!RR!"), 2)

    def test_exact_sector_set(self):
        for offset in (2048, 2560):
            changed = bytearray(self.lost)
            changed[offset] = 0
            with self.assertRaisesRegex(ValueError, "unmarked"):
                repair(self.spec, changed, self.donor)
        with self.assertRaisesRegex(ValueError, "length"):
            repair(self.spec, self.lost[:-1], self.donor)
        with self.assertRaisesRegex(ValueError, "reference"):
            repair(self.spec, self.lost, self.donor + b"X")

    def test_wrong_range_or_unrelated_changes(self):
        for pos, cause in ((2053, "adjacent"), (3078, "adjacent"), (2054, "after repair")):
            donor = bytearray(self.donor)
            donor[pos] = 0
            with self.subTest(pos=pos), self.assertRaisesRegex(ValueError, cause):
                repair(self.reference(donor), self.lost, donor)

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "synthetic"
            with image.open("xb") as stream:
                stream.truncate(2 * 1024**3)
            with self.assertRaises(FileExistsError):
                recover(image, None, Path(tmp), None)
            with self.assertRaisesRegex(ValueError, "private"):
                recover(image, None, Path(__file__).parent / "invalid", None)

    @unittest.skipUnless(os.getenv("REFERENCE_INPUT") and os.getenv("REFERENCE_DIR"),
                         "requires private ext4 copy and pinned reference packages")
    def test_stock_files(self):
        image = Path(os.environ["REFERENCE_INPUT"])
        directory = Path(os.environ["REFERENCE_DIR"])
        count = 0
        for spec in REFERENCES:
            original = debugfs(image, "cat " + spec.path)
            result = repair(spec, original, (directory / Path(spec.path).name).read_bytes())
            self.assertEqual(len(result), len(original))
            changed = {n for n in range(0, len(original), 512)
                       if original[n:n+512] != result[n:n+512]}
            self.assertEqual(changed, {start + 512 * i for start, _, size in spec.ranges
                                       for i in range(size)})
            count += len(changed)
        self.assertEqual(count, 32)
