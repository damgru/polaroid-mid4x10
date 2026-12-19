"""Synthetic local captures only."""
import hashlib
from pathlib import Path
import struct
import tempfile
import unittest

import recover_boot_regions as boot


def loader():
    data = bytearray(boot.SLOT)
    payload = b"U-Boot 2014.10-RK3126-10-g72e8534".ljust(4096, b"x")
    struct.pack_into("<8s6I", data, 0, b"LOADER  ", 0, 0, 0x60000000, len(payload),
                     boot.rockchip_crc(payload), 20)
    data[32:52] = hashlib.sha1(payload + data[16:24] + data[28:32], usedforsecurity=False).digest()
    data[boot.HEADER:boot.HEADER + len(payload)] = payload
    return bytes(data)


def layout():
    parts = []
    for i, name in enumerate(boot.NAMES):
        start = boot.STARTS[i] - boot.FW_BASE
        size = "-" if name == b"userdata" else hex(boot.STARTS[i+1] - boot.STARTS[i])
        parts.append(f"{size}@{start:#x}({name.decode()})")
    return b"CMDLINE:console=test mtdparts=test:" + ",".join(parts).encode()


class RegionTest(unittest.TestCase):
    def test_crc_and_trailer(self):
        data = b"123456789"
        self.assertEqual(boot.rockchip_crc(data), 0x889a9615)
        record = struct.pack("<4sI9sI", b"PARM", 9, data, 0x889a9615)
        self.assertEqual(boot.checked_payload(record, b"PARM"), data)
        for pos in (0, 4, 8, len(record) - 1):
            corrupt = bytearray(record)
            corrupt[pos] ^= 1
            with self.assertRaises(ValueError):
                boot.checked_payload(corrupt, b"PARM")

    def test_repair_only_marked_sectors(self):
        original = loader() * 4
        damaged = bytearray(original)
        for sector in (4, 6, 930):
            damaged[sector*512:(sector+1)*512] = b"!RR!" + bytes(508)
        self.assertEqual(boot.recover_uboot(bytes(damaged)), (original, 3))
        self.assertEqual(boot.recover_uboot(original), (original, 0))
        damaged[5 * 512] ^= 1
        with self.assertRaisesRegex(ValueError, "unmarked"):
            boot.recover_uboot(bytes(damaged))

    def test_reject_bad_loader(self):
        for position in (0, 16, 20, 24, 28, 32, boot.HEADER):
            bad = bytearray(loader())
            bad[position] ^= 1
            with self.subTest(position=position), self.assertRaises(ValueError):
                boot.recover_uboot(bytes(bad) * 4)
        for position in (512, boot.SLOT + 512, 3 * boot.SLOT):
            bad = bytearray(loader() * 4)
            bad[position:position+4] = b"!RR!"
            with self.subTest(position=position), self.assertRaises(ValueError):
                boot.recover_uboot(bytes(bad))

    def test_only_active_partition_map(self):
        cmd = layout()
        old = cmd.replace(b"0x400000@0x94000(system)", b"0x180000@0x28c000(system)")
        self.assertNotEqual(old, cmd)
        boot.check_layout(b"#" + old + b"\n" + cmd)
        for bad in (old, cmd + b"\n" + old, b"#" + cmd, cmd.replace(b"(boot)", b"(cache)"),
                    cmd.replace(b"0x14000(boot)", b"0x14001(boot)")):
            with self.assertRaises(ValueError):
                boot.check_layout(bad)

    def test_prefix_replicas_and_mode(self):
        prefix = bytearray(8 * boot.SLOT)
        cmd = layout()
        param = (struct.pack("<4sI", b"PARM", len(cmd)) + cmd +
                 struct.pack("<I", boot.rockchip_crc(cmd))).ljust(4096, bytes(1))
        for i in range(64, 4161, 1024):
            struct.pack_into("<I", prefix, i * 512, 0xfcdc8c3b)
        for i in range(8192, 16384, 1024):
            prefix[i*512:i*512 + 4096] = param
        boot.check_prefix(prefix, param)
        for offset in (64 * 512, 4160 * 512 + 12345, 15360 * 512 + 300):
            prefix[offset] ^= 1
            with self.assertRaises(ValueError):
                boot.check_prefix(prefix, param)
            prefix[offset] ^= 1
        for i in range(64, 4161, 1024):
            prefix[(i + 1) * 512 + 104] = 1
        with self.assertRaisesRegex(ValueError, "mode"):
            boot.check_prefix(prefix, param)

    def test_marker_names(self):
        for number, name in ((3, "resource"), (7, "backup"), (10, "kpanic")):
            self.assertEqual(boot.marker_report(number, b"!RR!" + bytes(508)),
                             f"{name}: unresolved sectors = 1")
        with self.assertRaises(ValueError):
            boot.marker_report(0, bytes(512))

    def test_private_output_is_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "copy"
            boot.save(path, b"private")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                boot.save(path, b"new")
            self.assertEqual(path.read_bytes(), b"private")
        with self.assertRaises(ValueError):
            boot.save(boot.ROOT / "disallowed", b"x")
