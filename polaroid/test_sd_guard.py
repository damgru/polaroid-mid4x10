"""Private SD PID 1 guard, including the host build of the actual ARM parser."""
import ctypes
import gzip
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from ram.system_disk import first_stage
from sd_guard import ACCEPT, REJECT, SOURCE, build, verify


UID = "12345678-9abc-4def-8123-456789abcdef"
CMD = b"console=ttyGS0  rdinit=/init storagemedia=sd\n"
HW = b'androidboot.hardware = "mid4x10"\n'
BOOT = f'androidboot.boot_part_uuid = "{UID}"\n'.encode()


class GuardTest(unittest.TestCase):
    def test_parser(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "guard.so"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-DSD_GUARD_HOST",
                            f'-DSD_BOOT_UUID="{UID}"', SOURCE, "-o", lib], check=True)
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

    @unittest.skipUnless(os.getenv("SD_GUARD_LOGS"), "needs the private two-boot guard run")
    def test_guest(self):
        logs = Path(os.environ["SD_GUARD_LOGS"])
        verify((logs / "wrong-medium.log").read_bytes(), accepted=False)
        verify((logs / "wrong-uuid.log").read_bytes(), accepted=False, wrong_uuid=True)
        verify((logs / "normal.log").read_bytes(), accepted=True)
