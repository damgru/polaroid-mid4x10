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


class SwapTest(unittest.TestCase):
    def test_require_page_out_and_only_ram_backed_swap(self):
        swap = b"Adding 524284k swap on /dev/block/zram0.  Priority:100 extents:1\n"
        log = (b"] MID4X10-coldboot-ready=true\n"
               b"processing action (early-boot) from (/system/etc/init/mid4x10-zram.rc:2)\n"
               + swap + b"Service 'exec 1 (/system/bin/mid4x10-swap-test)' "
               b"(pid 66) exited with status 0 waiting took 1 seconds\n"
               b"Received sys.powerctl='reboot'")
        system_disk.verify_zram(log)
        for bad in (log.replace(b"zram0", b"mmcblk0"), log.replace(b"524284", b"65532"),
                    log.replace(b"status 0", b"status 16"), log.replace(swap, b""),
                    log.replace(b"early-boot", b"boot"), log + swap.replace(b"zram0", b"vda")):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                system_disk.verify_zram(bad)
