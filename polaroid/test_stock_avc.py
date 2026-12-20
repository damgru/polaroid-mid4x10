"""Diskless Android ARM32 checks of the same executable used on stock."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from android import build_stock_avc as avc
from ram.smoke import build, run_guest


def boot(binary):
    system = Path(os.environ["AVC_PRODUCT"]) / "system"
    extra = [(d, 0o40755, b"") for d in ("system", "system/bin", "system/lib", "linkerconfig")]
    extra.append(("linkerconfig/ld.config.txt", 0o100644,
                  b"dir.probe = /system/bin\n[probe]\nnamespace.default.isolated = true\n"
                  b"namespace.default.search.paths = /system/lib\n"))
    for name in ("bin/bootstrap/linker", "lib/bootstrap/libc.so", "lib/bootstrap/libdl.so",
                 "lib/bootstrap/libm.so", "lib/liblog.so", "lib/libc++.so", "lib/libz.so"):
        extra.append(("system/" + name.replace("bootstrap/", ""), 0o100755, (system / name).read_bytes()))
    extra.append(("system/bin/probe", 0o100755, binary.read_bytes()))
    payload = build(thumb=True, first_stage=True, extra=extra)
    return run_guest(Path(os.environ["AVC_KERNEL"]), payload, 1024, cpus=3, timeout=100)


@unittest.skipUnless(all(os.getenv(k) for k in ("AVC_AOSP", "AVC_OUT", "AVC_LIB", "AVC_PRODUCT", "AVC_KERNEL")),
                     "requires the AOSP 17 product, AVC archive and virt kernel")
class StockAvcTest(unittest.TestCase):
    def probe(self, mode=None, cores=1, **options):
        with tempfile.TemporaryDirectory() as tmp:
            binary = avc.build(Path(os.environ["AVC_AOSP"]), Path(os.environ["AVC_OUT"]),
                               Path(os.environ["AVC_LIB"]), Path(tmp) / "probe", mode, cores, **options)
            return boot(binary)

    def test_decoded_frames(self):
        for mode, cores, expected in ((None, 1, b"4/4 I420 368640 bytes verified"),
                                      ("360p", 1, b"60/60 640x360 CRC verified"),
                                      ("720p", 3, b"60/60 1280x720 CRC verified")):
            with self.subTest(mode=mode):
                log = self.probe(mode, cores)
                self.assertIn(b"ARM32 libavc H264 " + expected, log)
                self.assertIn(b"Android child exited cleanly", log)
                if mode:
                    self.assertRegex(log, rb"cores=%d decode_us=[1-9]\d* including_crc_us=[1-9]\d*" % cores)

    def test_panel(self):
        for mode in ("360p", "720p"):
            with self.subTest(mode=mode):
                log = self.probe(mode, 3, panel=True)
                self.assertIn(b"Android child exited cleanly", log)
                self.assertIn(b"CRC verified", log)
                self.assertRegex(log, rb"XRGB8888 1024x600 render_us=[1-9]\d* combined_us=[1-9]\d* "
                                      rb"over_30fps_budget=([0-9]|[1-5][0-9]|60)\n")

    def test_direct_nv12(self):
        log = self.probe("720p", 3, nv12=True)
        self.assertIn(b"60/60 1280x720 NV12 CRC verified", log)
        self.assertIn(b"Android child exited cleanly", log)

    def test_last_frame_mismatch(self):
        chunks, sums = avc.motion(640, 360)
        sums[-1] ^= 1
        with patch.object(avc, "motion", return_value=(chunks, sums)):
            log = self.probe("360p")
        self.assertIn(b"Android child failed", log)
        self.assertNotIn(b"CRC verified", log)
