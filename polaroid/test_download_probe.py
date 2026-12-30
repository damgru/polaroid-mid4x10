"""Downloads APK and two-process guest evidence."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from audit_image import Ext4
from check_download_probe import verify
from prepare_vm_copy import prepare


LOG = b"""MID4X10-download-publish
Success
Status: ok
Activity: org.mid4x10.downloadprobe/.Probe
MID4X10-download-pid=1731
published pixels=57600
MID4X10-download-published
MID4X10-download-ok
MID4X10-download-remove
Status: ok
Activity: org.mid4x10.downloadprobe/.Probe
MID4X10-download-pid=1882
deleted pixels=57600
MID4X10-download-deleted
MID4X10-download-ok
"""


class DownloadProbeTest(unittest.TestCase):
    def test_round_trip(self):
        verify(LOG.replace(b"\n", b"\r\n"))
        for line in LOG.splitlines(keepends=True):
            with self.subTest(line=line), self.assertRaises(ValueError):
                verify(LOG.replace(line, b"", 1))
        for bad in (LOG * 2, LOG.replace(b"1731", b"1882"), LOG.replace(b"57600", b"57599"),
                    LOG.replace(b".Probe", b".Other"), LOG.replace(b"published", b"deleted"),
                    LOG.replace(b"Status: ok", b"Status: timeout"), LOG + b"MID4X10-download-error\n"):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                verify(bad)

    @unittest.skipUnless(all(os.getenv(key) for key in ("DW_SPLIT_SOURCE", "DW_WIDGET_AOSP", "DW_VM_OUT")),
                         "needs MID4X10 system, AOSP tree and product output")
    def test_no_requested_permissions(self):
        source = Path(os.environ["DW_SPLIT_SOURCE"])
        out = Path(os.environ["DW_VM_OUT"])
        roots = (Path(os.environ["DW_WIDGET_AOSP"]), out / "target/product/mid4x10")
        with tempfile.TemporaryDirectory(dir=source.parent) as tmp:
            image = Path(tmp) / "download.raw"
            prepare(source, image, vm_download_probe=roots)
            fs = Ext4(image)
            self.assertEqual(fs.contents("/system/etc/download_probe.bin"),
                             Path(__file__).with_name("ram").joinpath("download_probe.sh").read_bytes())
            apk = Path(tmp) / "probe.apk"
            apk.write_bytes(fs.contents("/system/etc/MidDownload.bin"))
            permissions = subprocess.check_output([out / "host/linux-x86/bin/aapt2", "dump", "permissions", apk])
            self.assertEqual(permissions.splitlines(), [b"package: org.mid4x10.downloadprobe"])
            with self.assertRaisesRegex(ValueError, "existing Downloads probe"):
                prepare(image, Path(tmp) / "again.raw", vm_download_probe=roots)
