"""Regression cases for early Android 17 zram and dex2oat startup."""
import unittest
from unittest.mock import Mock

from check_art_boot import check_artifacts, check_swap


class ArtBootTest(unittest.TestCase):
    def test_require_early_single_swap(self):
        grant = b"Adding 524284k swap on /dev/block/zram0. Priority:100 extents:1\n"
        log = (b"processing action (post-fs) from (/system/etc/init/mid4x10-zram.rc:2)\n"
               + grant + b"__mount(source=/dev/block/by-name/mid4x10-data,target=/data,type=ext4)=0: Success\n"
               b"starting service 'odsign'\nstarting service 'bpfloader'\n")
        check_swap(log)
        for bad in (log.replace(b"post-fs", b"early-boot"), log + grant, log.replace(grant, b"") + grant,
                    log.replace(b"zram0", b"mmcblk0"), log.replace(b"bpfloader", b"other"),
                    b"__vm_enough_memory: dex2oat32\n" + log, b"avc:  denied\n" + log):
            with self.assertRaises(ValueError):
                check_swap(bad)

    def test_require_complete_compilation(self):
        fs = Mock()
        fs.contents.return_value = b"odsign_record 1\n"
        fs.read.side_effect = [b"/10/100644/0/0/boot.oat/4096/", b"/12/040755/0/0/.//"]
        check_artifacts(fs)
        fs.contents.return_value = b"odsign_record 2\n"
        with self.assertRaisesRegex(ValueError, "ALL_OK"):
            check_artifacts(fs)
        fs.contents.return_value = b"odsign_record 1\n"
        fs.read.side_effect = [b"", b"/10/100644/0/0/boot.oat/4096/", b"/12/100644/0/0/tombstone_00/4096/"]
        with self.assertRaisesRegex(ValueError, "missing compiled"):
            check_artifacts(fs)
        with self.assertRaisesRegex(ValueError, "tombstones"):
            check_artifacts(fs)
