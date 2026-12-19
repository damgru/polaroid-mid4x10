"""Exercise the local restore protocol without publishing private archives."""
import io
import os
from pathlib import Path
import stat
import struct
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import rehearse_userdata as restore


class RestoreTest(unittest.TestCase):
    def test_exact_timestamp_and_binary_label(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "archive.tar"
            with tarfile.open(path, "w:") as out:
                member = tarfile.TarInfo("data")
                member.type = tarfile.DIRTYPE
                member.mode = 0o771
                member.uid, member.gid = 1000, 1001
                member.pax_headers = {"mtime": "1297903850.610012345",
                                      "SCHILY.xattr.security.selinux": "abc\0",
                                      "LIBARCHIVE.xattr.security.selinux": "YWJjAA"}
                out.addfile(member)
                member = tarfile.TarInfo("data/link")
                member.type = tarfile.SYMTYPE
                member.linkname = "/data/data"
                member.pax_headers = {"mtime": "0.000000001",
                                      "SCHILY.xattr.security.selinux": "abc\0",
                                      "LIBARCHIVE.xattr.security.selinux": "YWJjAA"}
                out.addfile(member)
            stream = io.BytesIO(restore.manifest(path, False))
            self.assertEqual(stream.read(1), b"\0")
            self.assertEqual(struct.unpack("<9I", stream.read(36)),
                             (5, stat.S_IFDIR | 0o771, 1000, 1001, 1297903850, 610012345, 4, 0, 0))
            self.assertEqual(stream.read(9), b"/dataabc\0")
            self.assertEqual(struct.unpack("<9I", stream.read(36))[4:], (0, 1, 4, 0, 10))
            self.assertEqual(stream.read(), b"/data/linkabc\0/data/data")
            self.assertEqual(restore.manifest(path, True)[0], 1)

    @unittest.skipUnless(all(os.getenv(k) for k in ("USERDATA_PRIVATE", "RESTORE_KERNEL", "RESTORE_AOSP")),
                         "requires private PAX pair and virtual ARM kernel")
    def test_virtual_disk_and_wrong_label(self):
        args = [Path(os.environ[k]) for k in ("RESTORE_AOSP", "RESTORE_KERNEL", "USERDATA_PRIVATE")]
        restore.exercise(*args)
        original = restore.manifest

        def wrong_label(path, writing):
            result = bytearray(original(path, writing))
            if not writing:
                length, = struct.unpack_from("<I", result, 1)
                result[1 + 36 + length] ^= 1
            return bytes(result)

        with patch.object(restore, "manifest", wrong_label), self.assertRaisesRegex(
                ValueError, "Restore check failed at [0-9]+ entry 0 errno"):
            restore.exercise(*args)
