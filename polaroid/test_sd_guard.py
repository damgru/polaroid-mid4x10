"""Private SD PID 1 guard, including the host build of the actual ARM parser."""
import ctypes
import gzip
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from ram.system_disk import first_stage
from sd_guard import ACCEPT, PROBE, REJECT, SOURCE, build, geometry, geometry_flags, shortened_data, uuid_flags, verify


UID = "12345678-9abc-4def-8123-456789abcdef"
UUIDS = tuple(str(i) + UID[1:] for i in range(1, 5))
CMD = b"console=ttyGS0  rdinit=/init storagemedia=sd\n"
HW = b'androidboot.hardware = "mid4x10"\n'
BOOT = f'androidboot.boot_part_uuid = "{UID}"\n'.encode()


class GuardTest(unittest.TestCase):
    def test_parser(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "guard.so"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-DSD_GUARD_HOST",
                            f'-DSD_BOOT_UUID="{UID}"',
                            '-DSD_GEOMETRY={"32","8","40","128","168","64","232","32"}',
                            SOURCE, "-o", lib], check=True)
            parser = ctypes.CDLL(str(lib)).sd_guard_accept
            parser.argtypes = [ctypes.c_char_p, ctypes.c_ulong] * 2

            def check(cmd=CMD, config=HW + BOOT):
                return parser(cmd, len(cmd), config, len(config))

            self.assertTrue(check())
            self.assertTrue(check(config=BOOT + HW))
            self.assertTrue(check(b"androidboot.boot_part_uuid=" + UID.encode() + b" " + CMD))
            for bad in (b"", CMD[:-1], b"storagemedia=emmc\n", b"storagemedia=sd\0\n", b"\n",
                        b"storagemedia=sd " + CMD, b"-- " + CMD, b"androidboot.boot_devices=a " + CMD,
                        b"androidboot.hardware=other " + CMD, b"androidboot.boot_part_uuid=other " + CMD,
                        b"storagemedia=emmc " + CMD, b'"x ' + CMD, b" " * 4096 + CMD):
                with self.subTest(cmd=bad):
                    self.assertFalse(check(bad))
            for config in (HW, BOOT, BOOT + HW + HW, HW + BOOT[:-1], HW + BOOT.replace(b"1234", b"1235")):
                self.assertFalse(check(config=config))

            library = ctypes.CDLL(str(lib))
            medium = library.sd_guard_type
            medium.argtypes = [ctypes.c_char_p, ctypes.c_ulong]
            for value in (b"SD\n", b"MMC\n", b"SDIO\n", b"SDcombo\n", b"SD", b"SD\n\0", b""):
                self.assertEqual(bool(medium(value, len(value))), value == b"SD\n")

            partition = library.sd_guard_partition
            partition.argtypes = [ctypes.c_ulong, ctypes.c_char_p, ctypes.c_ulong]
            boot = b"PARTNAME=boot\nPARTUUID=" + UID.encode() + b"\n"
            entries = [boot, b"PARTNAME=system\n", b"PARTNAME=mid4x10-data\n", b"PARTNAME=mid4x10-meta\n"]
            for number, entry in enumerate(entries, 1):
                event = b"MAJOR=179\n" + entry
                for index in range(6):
                    self.assertEqual(bool(partition(index, event, len(event))), number == index)
            for bad in (boot[:-1], boot * 2, boot.replace(b"1234", b"1235"), boot + b"PARTNAME=system\n",
                        boot + b"PARTUUID=other\n", boot.replace(b"PARTUUID", b"OTHERPARTUUID"),
                        boot + b"x=\0\n", boot + b"x" * 4096 + b"\n", b"PARTNAME=boot\n", b""):
                self.assertFalse(partition(1, bad, len(bad)))

            extent = library.sd_guard_extent
            extent.argtypes = [ctypes.c_ulong, ctypes.c_ulong, ctypes.c_char_p, ctypes.c_ulong]
            starts = (32, 40, 168, 232)
            sizes = (8, 128, 64, 32)
            for part, (start, size) in enumerate(zip(starts, sizes), 1):
                for is_size, expected in ((0, start), (1, size)):
                    value = f"{expected}\n".encode()
                    self.assertTrue(extent(part, is_size, value, len(value)))
                    for bad in (f"{expected + 1}\n".encode(), f"{expected} \n".encode(),
                                f"{expected};\n".encode(), f"{expected}x\n".encode(),
                                str(expected).encode()):
                        with self.subTest(part=part, is_size=is_size, bad=bad):
                            self.assertFalse(extent(part, is_size, bad, len(bad)))
            for part, is_size in ((0, 0), (5, 0), (1, 2), (0, 1), (5, 1)):
                self.assertFalse(extent(part, is_size, b"32\n", 3))

    @unittest.skipUnless(shutil.which("sfdisk"), "needs util-linux sfdisk")
    def test_short_data_only_changes_the_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            card = directory / "fixture.raw"
            with card.open("xb") as stream:
                stream.truncate(16 << 20)
            table = "label: gpt\n" + "".join(
                f"size=2048, name={name}\n"
                for name in ("boot", "system", "mid4x10-data", "mid4x10-meta"))
            subprocess.run(["sfdisk", "--no-reread", "--no-tell-kernel", card],
                           input=table, text=True, stdout=subprocess.PIPE, check=True)
            original = geometry(card)
            from sd_guard import changed_card, guard_layout
            ids = guard_layout(card)["sd_uuids"]
            card.chmod(0o400)
            for part in (1, 3):
                control = changed_card(card, directory, ids[0], part=part)
                other = guard_layout(control)["sd_uuids"]
                self.assertEqual(geometry(control), original)
                self.assertEqual([i for i in range(4) if ids[i] != other[i]], [part - 1])
                self.assertEqual(guard_layout(card)["sd_uuids"], ids)
                with self.assertRaisesRegex(ValueError, "fresh negative"):
                    changed_card(card, directory, ids[0], part=part)
            card.chmod(0o600)
            disk = shortened_data(card, directory)
            self.assertEqual(geometry(card), original)
            self.assertEqual(geometry(disk), original[:5] + (original[5] - 1,) + original[6:])
            with self.assertRaisesRegex(ValueError, "fresh negative"):
                shortened_data(card, directory)

    def test_uuid_flags(self):
        self.assertEqual(uuid_flags(UID, None), [])
        self.assertTrue(uuid_flags(UID, UUIDS))
        for bad in ((), UUIDS[:-1], UUIDS + ("5" + UID[1:],), ("5" + UID[1:],) + UUIDS[1:]):
            with self.subTest(uuids=bad), self.assertRaises(ValueError):
                uuid_flags(UID, bad)
        for index, uid in enumerate(UUIDS):
            for invalid in (None, 42, "", "invalid", "00000000-0000-0000-0000-000000000000",
                            uid.upper(), uid.replace("-", ""), UUIDS[index - 1]):
                with self.subTest(index=index, invalid=invalid), self.assertRaises(ValueError):
                    uuid_flags(UID, UUIDS[:index] + (invalid,) + UUIDS[index + 1:])

    def test_ramdisk_partition_uuids(self):
        args = dict(sd=True, metadata=True, sd_uuids=UUIDS)
        with self.assertRaises(ValueError):
            first_stage(b"original", **args)
        payload = gzip.decompress(first_stage(b"original", sd_guard_uuid=UID, **args))
        for uid in UUIDS:
            self.assertIn(f"PARTUUID={uid}".encode(), payload)

    def test_partition_uuids(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "guard.so"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-DSD_GUARD_HOST",
                            f'-DSD_BOOT_UUID="{UID}"', *uuid_flags(UID, UUIDS), SOURCE, "-o", lib], check=True)
            partition = ctypes.CDLL(str(lib)).sd_guard_partition
            partition.argtypes = [ctypes.c_ulong, ctypes.c_char_p, ctypes.c_ulong]
            names = ("boot", "system", "mid4x10-data", "mid4x10-meta")
            for number, (name, uid) in enumerate(zip(names, UUIDS), 1):
                prefix = f"MAJOR=179\nPARTNAME={name}\n".encode()
                field = f"PARTUUID={uid}\n".encode()
                other = f"PARTUUID={UUIDS[number % 4]}\n".encode()
                event = prefix + field
                for index in range(6):
                    with self.subTest(number=number, index=index):
                        self.assertEqual(bool(partition(index, event, len(event))), number == index)
                for bad in (b"", other, field + field, field + other, other + field, field[:-1],
                            b"OTHER" + field, field.replace(b"abcdef", b"abcdee")):
                    with self.subTest(number=number, bad=bad):
                        self.assertFalse(partition(number, prefix + bad, len(prefix + bad)))

    def test_exact_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "guard.so"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-DSD_GUARD_HOST",
                            f'-DSD_BOOT_UUID="{UID}"', '-DSD_SECTORS="15523840"', SOURCE, "-o", lib],
                           check=True)
            capacity = ctypes.CDLL(str(lib)).sd_guard_capacity
            capacity.argtypes = [ctypes.c_char_p, ctypes.c_ulong]
            self.assertTrue(capacity(b"15523840\n", 9))
            for bad in (b"", b"8388608\n", b"15524864\n", b"15523840", b"015523840\n",
                        b"15523840\n0\n", b"15523840\0\n", b"42949672960\n"):
                self.assertFalse(capacity(bad, len(bad)))
        layout = (32, 8, 40, 128, 168, 64, 232, 32)
        normal = build(UID, extents=layout)
        fitted = build(UID, extents=layout, sectors=15523840)
        self.assertNotIn(b"/sys/block/mmcblk0/size", normal)
        self.assertIn(b"/sys/block/mmcblk0/size", fitted)
        self.assertIn(b"15523840", fitted)
        for extents in (None, layout[:-2] + (15523800, 32)):
            with self.assertRaisesRegex(ValueError, "fitting extents"):
                build(UID, extents=extents, sectors=15523840)

    def test_compiled_layout(self):
        layout = (32, 8, 40, 128, 168, 64, 232, 32)
        self.assertEqual(geometry_flags(layout),
                         ['-DSD_GEOMETRY={"32","8","40","128","168","64","232","32"}'])
        for bad in (layout[:-1], layout + (264, 1), layout[:-1] + (0,), layout[:-1] + (True,),
                    layout[:-1] + ("1",), layout[:-2] + (231, 32), layout[:-2] + (2**32 - 1, 2)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                build(UID, extents=bad)
        with self.assertRaises(ValueError):
            first_stage(b"original", sd=True, metadata=True, sd_extents=layout)
        kwargs = dict(sd=True, metadata=True, sd_guard_uuid=UID)
        packed = first_stage(b"original", sd_extents=layout, **kwargs)
        self.assertNotEqual(packed, first_stage(b"original", sd_extents=layout[:-1] + (31,), **kwargs))
        self.assertEqual(packed, first_stage(b"original", sd_extents=layout, **kwargs))

    def test_live_evidence(self):
        start = b"Kernel command line: " + CMD
        seen = b"mmcblk0: p1 p2 p3 p4\n" + PROBE + b"\n"
        passed = start + seen + ACCEPT + b"\ninit: Switching root\n"
        refused = start + seen + REJECT
        verify(passed, accepted=True, live=True)
        verify(refused, accepted=False, wrong_card=True)
        for log in (passed.replace(PROBE, b""), passed.replace(b" p4", b""), passed + PROBE):
            with self.assertRaises(ValueError):
                verify(log, accepted=True, live=True)
        with self.assertRaises(ValueError):
            verify(refused, accepted=False, wrong_uuid=True, live=True)
        with self.assertRaises(ValueError):
            verify(refused + b"EXT4-fs (mmcblk0p2)", accepted=False, wrong_card=True)

    def test_ramdisk(self):
        for uid in (UID.upper(), "00000000-0000-0000-0000-000000000000", "invalid"):
            with self.assertRaises(ValueError):
                build(uid)
        with self.assertRaises(ValueError):
            first_stage(b"original", sd_guard_uuid=UID)
        args = dict(sd=True, metadata=True)
        self.assertNotIn(b"init.android", gzip.decompress(first_stage(b"original", **args)))
        payload = first_stage(b"original", sd_guard_uuid=UID, **args)
        self.assertEqual(payload, first_stage(b"original", sd_guard_uuid=UID, **args))
        unpacked = gzip.decompress(payload)
        for marker in (b"init.android", b"original", ACCEPT, REJECT, UID.encode()):
            self.assertIn(marker, unpacked)

    def test_console(self):
        start = b"Kernel command line: " + CMD
        passed = start + ACCEPT + b"\ninit: init first stage started!\ninit: Switching root\n"
        refused = start.replace(b"=sd", b"=emmc") + REJECT
        verify(passed, accepted=True)
        verify(refused, accepted=False)
        for log in (passed + REJECT, passed.replace(ACCEPT, b""), start + ACCEPT,
                    b"EXT4-fs (mmcblk0p4)" + passed, passed + passed):
            with self.assertRaises(ValueError):
                verify(log, accepted=True)
        for log in (refused + ACCEPT, refused + b"init: init first stage", start + REJECT):
            with self.assertRaises(ValueError):
                verify(log, accepted=False)

    @unittest.skipUnless(os.getenv("SD_GUARD_LOGS"), "needs private SD guard logs")
    def test_guest(self):
        logs = Path(os.environ["SD_GUARD_LOGS"])
        normal = (logs / "normal.log").read_bytes()
        live = PROBE in normal or (logs / "wrong-card.log").exists()
        verify((logs / "wrong-medium.log").read_bytes(), accepted=False, live=live)
        verify((logs / "wrong-uuid.log").read_bytes(), accepted=False, wrong_uuid=True, live=live)
        if live:
            verify((logs / "wrong-card.log").read_bytes(), accepted=False, wrong_card=True)
        if (logs / "short-data.log").exists():
            verify((logs / "short-data.log").read_bytes(), accepted=False, wrong_card=True)
        verify(normal, accepted=True, live=live)
