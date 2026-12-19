import hashlib
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import extract_touch as touch


class TouchTableTest(unittest.TestCase):
    def setUp(self):
        self.table = b"".join(
            struct.pack("<II", 0xf0, page) +
            b"".join(struct.pack("<II", reg, 0) for reg in range(0, 128, 4))
            for page in touch.PAGES
        )

    def test_structure_and_hash(self):
        self.assertEqual(len(self.table), 39072)
        with patch.object(touch, "TABLE_SHA256", hashlib.sha256(self.table).hexdigest()):
            touch.validate(self.table)
            for pos, message in ((4, "page"), (8, "register"), (-1, "payload")):
                changed = bytearray(self.table)
                changed[pos] ^= 1
                with self.assertRaisesRegex(ValueError, message):
                    touch.validate(changed)
            with self.assertRaisesRegex(ValueError, "truncated"):
                touch.validate(self.table[:-1])

    def test_unknown_stream_is_never_decompressed(self):
        with patch.object(touch.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "kernel stream"):
                touch.extract(bytes(20000))
            run.assert_not_called()

    def test_private_output_is_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            target = directory / touch.NAME
            touch.save(directory, self.table)
            self.assertEqual(target.stat().st_mode & 0o077, 0)
            with self.assertRaises(FileExistsError):
                touch.save(directory, b"")
            self.assertEqual(target.read_bytes(), self.table)
            alias = directory / "repo"
            alias.symlink_to(Path(__file__).resolve().parent)
            with self.assertRaisesRegex(ValueError, "outside"):
                touch.save(alias, self.table)
