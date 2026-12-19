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

    def test_require_precompiled_art(self):
        groups = ("primary_bcp", "secondary_bcp", "system_server")
        results = "".join(f"<{group}_compilation_millis>0</{group}_compilation_millis>"
                          f'<{group}_dex2oat_result status="5" exit-code="-1" signal="0"/>'
                          for group in groups)
        metrics = ("<odrefresh_metrics><odrefresh_metrics_version>4</odrefresh_metrics_version>"
                   "<stage_reached>60</stage_reached><status>1</status>"
                   f"<art_apex_version>37</art_apex_version>{results}</odrefresh_metrics>").encode()
        cache = (b'<cacheInfo><artModuleInfo name="com.android.art" versionCode="37"/>'
                 b'<systemProperties><item k="ro.dalvik.vm.enable_uffd_gc" v="true"/>'
                 b'</systemProperties></cacheInfo>')

        def check(report=metrics, info=cache, files=b"", sign=b"odsign_record 1"):
            fs, system = Mock(), Mock()
            fs.contents.side_effect = [sign, report, info]
            fs.read.side_effect = [files, b"/12/040755/0/0/.//"]
            check_artifacts(fs, system)
            system.regular.assert_any_call("/system/framework/arm/boot.art")
            system.regular.assert_any_call("/system/framework/oat/arm/services.odex")

        check()
        for bad in (metrics.replace(b">60<", b">30<"), metrics.replace(b">1<", b">4<"),
                    metrics.replace(b">0<", b">5<"), metrics.replace(b">37<", b">38<")):
            with self.assertRaises(ValueError):
                check(report=bad)
        for group in groups:
            key = group.encode() + b'_dex2oat_result status="'
            with self.assertRaises(ValueError):
                check(report=metrics.replace(key + b"5", key + b"3"))
        with self.assertRaises(ValueError):
            check(info=cache.replace(b"true", b"false"))
        with self.assertRaises(ValueError):
            check(files=b"/10/100644/0/0/boot_minimal.oat/4096/")
        with self.assertRaises(ValueError):
            check(sign=b"odsign_record 2")
