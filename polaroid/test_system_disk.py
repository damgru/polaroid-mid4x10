"""Keep the virtio test distinct from recovery and physical storage."""
from pathlib import Path
import tempfile
import unittest

from ram import second_stage, system_disk
from ram.smoke import run_guest
from test_ram_abi import files


class SystemDiskTest(unittest.TestCase):
    def test_ramdisk_requires_system(self):
        parts = dict(files(system_disk.first_stage(b"static-init")))
        self.assertEqual(parts["init"], b"static-init")
        self.assertEqual(parts["fstab.virt"].split(),
                         [b"/dev/block/vda", b"/system", b"ext4", b"ro,noatime",
                          b"wait,first_stage_mount"])
        self.assertFalse(any(name.startswith("system/") for name in parts))
        self.assertNotIn("sepolicy", parts)

    def test_no_devices_or_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "raw"
            target.touch()
            link = Path(tmp) / "indirect"
            link.symlink_to(target)
            for path in (link, Path("/dev/null"), Path(tmp)):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    run_guest(None, b"", 512, system_disk=path)

    def test_reject_recovery(self):
        with self.assertRaisesRegex(ValueError, "Unexpected recovery"):
            second_stage.verify(b"First stage mount skipped (recovery mode)", system_disk=True)
