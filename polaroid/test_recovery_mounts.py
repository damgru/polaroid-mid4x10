import os
from pathlib import Path
import subprocess
import sys
import unittest

from check_recovery_mounts import check_risks
from ram.build import archive


INIT = (b"import /init.bootmode.${ro.bootmode}.rc\non late-init\n    trigger fs\n"
        b"service recovery /sbin/recovery\n")
EMMC = b"on fs\n    mount ext4 /dev/block/platform/emmc/by-name/cache /cache wait discard\n"
UNKNOWN = b"on fs\n    mount ext4 mtd@cache /cache wait discard\n"


def fixture(init=INIT, emmc=EMMC, unknown=UNKNOWN, extra=()):
    return archive(b"", [("init.rc", 0o100644, init), ("init.bootmode.emmc.rc", 0o100644, emmc),
                         ("init.bootmode.unknown.rc", 0o100644, unknown), *extra])


class StorageRiskTest(unittest.TestCase):
    def test_detect_and_reject_other_profiles(self):
        check_risks(fixture())
        check_risks(fixture() + b"\0\0")
        for payload in (fixture(init=INIT.replace(b"trigger fs", b"# trigger fs")),
                        fixture(emmc=EMMC.replace(b"wait", b"ro")),
                        fixture(unknown=UNKNOWN.replace(b"discard", b"nodiscard")),
                        fixture(emmc=EMMC.replace(b"on fs", b"on post-fs")),
                        fixture(unknown=UNKNOWN.replace(b"mount", b"# mount")),
                        fixture(extra=[("init.rc", 0o100644, INIT)]),
                        fixture()[:-3], fixture() + b"xx", fixture() + fixture()):
            with self.assertRaises(ValueError):
                check_risks(payload)

    @unittest.skipUnless(os.getenv("STOCK_DTB") and os.getenv("STOCK_RECOVERY"), "needs stock images")
    def test_private_recovery_never_passes_read_only_gate(self):
        command = [sys.executable, "-B", Path(__file__).with_name("check_recovery_mounts.py"),
                   os.environ["STOCK_DTB"], os.environ["STOCK_RECOVERY"]]
        result = subprocess.run(command, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith(b"UNSAFE for read-only rescue"))
        self.assertEqual(result.stderr, b"")
