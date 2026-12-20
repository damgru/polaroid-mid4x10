"""Synthetic ext4 metadata and optional private Android 17 SD evidence."""
import os
from pathlib import Path
import struct
import unittest

from check_media_projects import check_records, checksum, listing

SEED = 0x12345678
FILES = ("txt", "mp3", "mp4", "jpg")
LOG = "".join(f"{n} -rw-rw---- 1 10123 1023 12 2026-01-01 10:00 test.{ext}\r\n"
              for n, ext in enumerate(FILES, 41)).encode()


def record(n, project):
    inode = bytearray(256)
    struct.pack_into("<HHI", inode, 0, 0o100660, 10123, 12)
    struct.pack_into("<HH", inode, 24, 1023, 1)
    struct.pack_into("<I", inode, 100, 177)
    struct.pack_into("<H", inode, 128, 32)
    struct.pack_into("<I", inode, 156, project)
    crc = checksum(SEED, n, inode)
    struct.pack_into("<H", inode, 124, crc & 65535)
    struct.pack_into("<H", inode, 130, crc >> 16)
    return bytes(inode)


class MediaProjectsTest(unittest.TestCase):
    def test_listing(self):
        for log in (LOG + LOG, LOG.replace(b"41 ", b"42 "), LOG.replace(b"txt", b"jpg"),
                    LOG.replace(b"10123", b"10000", 1), LOG.replace(b"12 ", b"13 ")):
            with self.assertRaises(ValueError):
                listing(log)

    def test_records(self):
        data = b"".join(record(i + 41, i + 1000) for i in range(4))
        self.assertEqual(check_records(data * 2, SEED, LOG),
                         {"txt": 1000, "mp3": 1001, "mp4": 1002, "jpg": 1003})
        corrupt = bytearray(data)
        corrupt[156] ^= 1
        for bad in (data[:-1], data + record(41, 1003), b"x" + data, corrupt,
                    record(43, 1000) + data[256:]):
            with self.assertRaises(ValueError):
                check_records(bad, SEED, LOG)
        with self.assertRaises(ValueError):
            check_records(data, SEED ^ 1, LOG)

    @unittest.skipUnless(os.getenv("MEDIA_CAPTURE"), "needs the private SD overlay and console")
    def test_private(self):
        check_records(Path(os.environ["MEDIA_CAPTURE"]).read_bytes(), int(os.environ["MEDIA_SEED"], 0),
                      Path(os.environ["MEDIA_LISTING"]).read_bytes())
