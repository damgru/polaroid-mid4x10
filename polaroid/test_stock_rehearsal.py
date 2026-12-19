"""Check the restore rehearsal with synthetic metadata and no devices."""
import hashlib
from io import BytesIO
import struct
import unittest

from recover_boot_regions import rockchip_crc
from stock_rehearsal import digest, partition_args, repair_inode
from test_recover_boot_regions import layout


def parameter(cmd):
    return struct.pack("<4sI", b"PARM", len(cmd)) + cmd + struct.pack("<I", rockchip_crc(cmd))


class RehearsalTest(unittest.TestCase):
    def test_partition_map(self):
        parts = partition_args(parameter(layout())).split(",")
        self.assertEqual(len(parts), 13)
        self.assertEqual(parts[0], "blkdevparts=vda:4194304@8388608(uboot)ro")
        self.assertEqual(parts[4], "12582912@46137344(boot)ro")
        self.assertEqual(parts[10], "2147483648@314572800(system)ro")
        self.assertEqual(parts[-1], "-@2529165312(userdata)ro")
        self.assertTrue(all(entry.endswith(")ro") for entry in parts))
        for bad in (parameter(layout())[:-1], parameter(layout().replace(b"0x94000", b"0x94001"))):
            with self.assertRaises(ValueError):
                partition_args(bad)

    def test_only_resize_size_changes(self):
        header = bytearray(b"X" * 1048576)
        struct.pack_into("<I", header, 210436, 197189632)
        expected = header.copy()
        struct.pack_into("<I", expected, 210436, 201396224)
        self.assertEqual(repair_inode(bytes(header)), expected)
        for bad in (header[:-1], expected, bytes(len(header))):
            with self.assertRaises(ValueError):
                repair_inode(bytes(bad))

    def test_readback_limits(self):
        payload = b"y" * 1048577
        self.assertEqual(digest(BytesIO(payload + b"z"), len(payload)), hashlib.sha256(payload).digest())
        with self.assertRaises(ValueError):
            digest(BytesIO(payload), len(payload) + 1)
