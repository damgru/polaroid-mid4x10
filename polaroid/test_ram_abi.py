"""Check ARM entry point encoding inside the actual newc archive."""
import gzip
import shutil
import struct
import unittest

from ram.build import build


def files(payload):
    data = gzip.decompress(payload)
    start = 0
    while True:
        if data[start:start + 6] != b"070701":
            raise ValueError("invalid newc magic")
        size = int(data[start + 54:start + 62], 16)
        length = int(data[start + 94:start + 102], 16)
        path = data[start + 110:start + 110 + length - 1].decode()
        if path == "TRAILER!!!":
            return
        body = (start + 110 + length + 3) & ~3
        yield path, data[body:body + size]
        start = (body + size + 3) & ~3


@unittest.skipUnless(shutil.which("clang") and shutil.which("ld.lld"), "requires clang and lld")
class RamAbiTest(unittest.TestCase):
    def test_default_and_thumb(self):
        for thumb in (False, True):
            with self.subTest(thumb=thumb):
                contents = dict(files(build(thumb=thumb)))
                self.assertEqual(set(contents), {"init", "proc", "dev", "dev/console"})
                binary = contents["init"]
                self.assertEqual(binary[:6], b"\x7fELF\x01\x01")
                self.assertEqual(struct.unpack_from("<H", binary, 18)[0], 40)
                self.assertEqual(struct.unpack_from("<I", binary, 24)[0] & 1, int(thumb))

    def test_optional_files_do_not_leak_into_normal_archive(self):
        extra = [("system", 0o40755, b""), ("system/file", 0o100644, b"example")]
        test = dict(files(build(thumb=True, extra=extra)))
        self.assertEqual(test["system/file"], b"example")
        self.assertNotIn("system", dict(files(build())))
