from io import BytesIO
import unittest

from audit_system import scan, unresolved


class AuditTest(unittest.TestCase):
    def test_only_sector_boundaries(self):
        data = bytearray(1024**2 + 512)
        for pos in (0, 511, 1024**2):
            data[pos:pos + 4] = b"!RR!"
        self.assertEqual(scan(BytesIO(data)), (2049, {0, 2048}))

    def test_partial_copy_does_not_clear_missing_tail(self):
        self.assertEqual(unresolved({1, 2, 3}, [(3, {2})]), {2, 3})

    def test_reject_empty_and_partial_sector(self):
        for size in (0, 511, 513):
            with self.assertRaises(ValueError):
                scan(BytesIO(bytes(size)))
