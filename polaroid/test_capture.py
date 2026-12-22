"""Private collector to PAX cross-checks using a synthetic file and socket."""
import hashlib
import io
import os
from pathlib import Path
import stat
import struct
import tarfile
import tempfile
import unittest

from check_capture import check_sources


def record(name, mode, size):
    return (struct.pack("<I", len(name)) + name +
            struct.pack("<10Q", mode, 0, 0, 1, 1, size, 1, 2, 3, 4) + bytes(4))


class CaptureTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.archive = self.folder / "pair.tar"
        with tarfile.open(self.archive, "w:") as archive:
            entry = tarfile.TarInfo("data/test")
            entry.pax_headers = {"mtime": "1.000000002", "ctime": "3.000000004"}
            entry.size = 3
            archive.addfile(entry, io.BytesIO(b"abc"))
        first = record(b"./test", stat.S_IFREG | 0o644, 3)
        tail = record(b"./socket", stat.S_IFSOCK, 0) + bytes(4) + b"DONE"
        self.copy = b"COPY" + first + b"abc" + tail
        self.meta = b"META" + first + tail

    def write(self, copy, meta):
        with (self.folder / "checksums.private").open("w") as out:
            for run in ("first", "second"):
                for phase in ("before", "copy", "after"):
                    data = copy if phase == "copy" else meta
                    name = run + "." + phase
                    (self.folder / name).write_bytes(data)
                    print(hashlib.sha256(data).hexdigest(), name, sep="  ", file=out)

    def test_compare_to_source(self):
        self.write(self.copy, self.meta)
        check_sources(self.folder, self.archive)
        for copy, meta in [(self.copy.replace(b"abc", b"xyz"), self.meta),
                           (self.copy, self.meta.replace(b"test", b"lost")),
                           (self.copy + b"x", self.meta), (self.copy[:-1], self.meta),
                           (self.copy.replace(b"test", b"lost"), self.meta.replace(b"test", b"lost"))]:
            self.write(copy, meta)
            with self.assertRaises(ValueError):
                check_sources(self.folder, self.archive)

    def test_original_digests_and_independent_files(self):
        self.write(self.copy, self.meta)
        second = self.folder / "second.copy"
        second.write_bytes(self.copy + b"x")
        with self.assertRaisesRegex(ValueError, "digest"):
            check_sources(self.folder, self.archive)
        second.unlink()
        second.hardlink_to(self.folder / "first.copy")
        with self.assertRaisesRegex(ValueError, "capture file"):
            check_sources(self.folder, self.archive)

    @unittest.skipUnless(os.getenv("USERDATA_COLLECTOR"), "requires private collector streams")
    def test_private(self):
        folder = Path(os.environ["USERDATA_COLLECTOR"])
        check_sources(folder, folder / "userdata-a.tar")
