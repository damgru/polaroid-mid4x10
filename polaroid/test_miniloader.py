"""Offline recovery identity checks. No device or network access."""
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import check_miniloader as mini
from recover_boot_regions import rockchip_crc
from test_recover_boot_regions import layout


def checksum(data):
    struct.pack_into("<I", data, len(data) - 4, rockchip_crc(data[:-4]))
    return data


def package():
    image = bytearray(mini.PACKAGE_SIZE)
    struct.pack_into("<4sHIIH5BI", image, 0, b"BOOT", 102, 0x225, 0, 2015, 5, 27, 21, 9, 55, 0x33313241)
    for i, (count, offset) in enumerate(((1, 102), (1, 159), (2, 216))):
        struct.pack_into("<BIB", image, 25 + i * 6, count, offset, 57)
    start = 330
    for i, (kind, name, size) in enumerate(mini.ENTRIES):
        mini.ENTRY.pack_into(image, 102 + 57*i, 57, kind, name.encode("utf-16le"), start, size, 0)
        image[start:start+size] = bytes([i + 1]) * size
        start += size
    return checksum(image)


class LoaderTest(unittest.TestCase):
    def test_bad_directory_and_recomputed_crc(self):
        image = package()
        for offset, reason in ((6, "2.25"), (25, "directory"), (102, "section"), (159+45, "section"),
                               (216+49, "section"), (273+5, "section"), (331, "unrecognized")):
            damaged = image.copy()
            damaged[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, reason):
                mini.flash_sections(checksum(damaged))
        image[-1] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            mini.flash_sections(image)
        with self.assertRaisesRegex(ValueError, "length"):
            mini.flash_sections(image[:-1])

    def test_replicated_damage(self):
        image = package()
        cmd = layout()
        param = (struct.pack("<4sI", b"PARM", len(cmd)) + cmd +
                 struct.pack("<I", rockchip_crc(cmd))).ljust(4096, b"\0")
        prefix = bytearray(8 << 20)
        for i in range(8192, 16384, 1024):
            prefix[i*512:i*512+4096] = param
        block = bytearray(512 << 10)
        struct.pack_into("<I", block, 0, 0xfcdc8c3b)
        struct.pack_into("<3H", block, 512+18, 0x2015, 0x0527, 0x0225)
        struct.pack_into("<2H", block, 512+96, 136, 1)
        struct.pack_into("<5H", block, 512+502, 0, 1, 2, 3, 4)
        block[2048:136*512] = image[49482:-4]
        starts = [i*512 for i in range(64, 4161, 1024)]
        for start in starts:
            prefix[start:start+len(block)] = block
        with patch.object(mini, "REFERENCE", mini.hashlib.sha256(image).hexdigest()):
            mini.compare(prefix, param, image)
            for offset, reason in ((530, "date"), (608, "extent"), (1014, "index"),
                                   (2048, "FlashData"), (136*512-1, "FlashBoot")):
                for start in starts:
                    prefix[start+offset] ^= 1
                with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, reason):
                    mini.compare(prefix, param, image)
                for start in starts:
                    prefix[start+offset] ^= 1
            prefix[starts[-1]+2048] ^= 1
            with self.assertRaisesRegex(ValueError, "copies"):
                mini.compare(prefix, param, image)

    def test_backup_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "backup"
            path.write_bytes(package())
            with self.assertRaisesRegex(ValueError, "full backup"):
                mini.check_backup(path)
            with path.open("wb") as stream:
                stream.seek(4096)
                stream.write(package())
                stream.truncate(64 << 20)
            with self.assertRaisesRegex(ValueError, "2.19"):
                mini.check_backup(path)

    @unittest.skipUnless(all(os.getenv(k) for k in ("EMMC_BACKUP", "STOCK_PARM", "MINI_LOADER")),
                         "needs private prefix, backup, PARM and reference")
    def test_private(self):
        folder = Path(os.environ["EMMC_BACKUP"])
        mini.audit(folder / "mmcblk0.raw", Path(os.environ["STOCK_PARM"]), Path(os.environ["MINI_LOADER"]))
        mini.check_backup(folder / "mmcblk0p7.raw")
