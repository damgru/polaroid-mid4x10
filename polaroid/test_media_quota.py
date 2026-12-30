"""Android framework media byte counters and private ext4 staging."""
from io import BytesIO
import os
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from audit_image import Ext4
from check_media_quota import verify
from prepare_vm_copy import prepare


LOG = b"""MID4X10-media-start
MID4X10-media-bytes 40960 4096 8192 12288
MID4X10-media-directory 16
MID4X10-media-blocks txt 128
MID4X10-media-blocks mp3 256
MID4X10-media-blocks mp4 512
MID4X10-media-blocks jpg 1024
MID4X10-media-written
MID4X10-media-bytes 1032192 135168 270336 536576
MID4X10-media-text
MID4X10-media-bytes 114688 4096 8192 12288
MID4X10-media-empty
MID4X10-media-bytes 49152 4096 8192 12288
MID4X10-media-clean
MID4X10-media-bytes 40960 4096 8192 12288
MID4X10-media-pass
"""


class MediaQuotaTest(unittest.TestCase):
    def test_exact_deltas_on_nonempty_volume(self):
        verify(b"echo MID4X10-media-fail\n" + LOG.replace(b"\n", b"\r\n"))

    def test_reject_incomplete_or_wrong_charges(self):
        for line in LOG.splitlines(keepends=True):
            with self.subTest(line=line), self.assertRaises(ValueError):
                verify(LOG.replace(line, b"", 1))
        for bad in (LOG * 2, LOG.replace(b"mp4 512", b"mp4 520"), LOG.replace(b"txt 128", b"txt 0"),
                    LOG + b"MID4X10-media-fail\n",
                    LOG.replace(b"135168 270336", b"270336 135168"),
                    LOG.replace(b"536576", b"536577"),
                    LOG.replace(b"114688", b"40960"),
                    LOG.replace(b"40960", b"-1"),
                    LOG.replace(b"40960", b"1"),
                    LOG.replace(b"empty", b"written"),
                    LOG.replace(b"clean\nMID4X10-media-bytes 40960", b"clean\nMID4X10-media-bytes 45056")):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                verify(bad)

    @unittest.skipUnless(all(os.getenv(key) for key in ("DW_SPLIT_SOURCE", "DW_WIDGET_AOSP", "DW_VM_OUT")),
                         "needs MID4X10 system, AOSP tree and product output")
    def test_private_stage(self):
        source = Path(os.environ["DW_SPLIT_SOURCE"])
        roots = (Path(os.environ["DW_WIDGET_AOSP"]), Path(os.environ["DW_VM_OUT"]))
        with tempfile.TemporaryDirectory(dir=source.parent) as tmp:
            image = Path(tmp) / "quota.raw"
            prepare(source, image, vm_media_quota=roots)
            fs = Ext4(image)
            for driver in ("media_quota", "media_rmdir"):
                self.assertEqual(fs.contents(f"/system/etc/{driver}.bin"),
                                 Path(__file__).with_name("ram").joinpath(driver + ".sh").read_bytes())
            with ZipFile(BytesIO(fs.contents("/system/etc/media-quota.jar"))) as jar:
                dex = jar.read("classes.dex")
                self.assertEqual(dex[:4], b"dex\n")
                for symbol in (b"LMediaQuota;", b"isQuotaSupported", b"queryExternalStatsForUser"):
                    self.assertIn(symbol, dex)
            with self.assertRaisesRegex(ValueError, "existing media quota probe"):
                prepare(image, Path(tmp) / "again.raw", vm_media_quota=roots)
