"""Run both AOSP 17 libyuv probes on diskless ARM virt, never via ADB."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

if __package__:
    from .ram.smoke import build, run_guest
else:
    from ram.smoke import build, run_guest


@unittest.skipUnless(all(os.getenv(k) for k in ("YUV_AOSP", "YUV_OUT", "YUV_KERNEL")),
                     "requires the Android 17 ARM product and a virt kernel")
class YuvTest(unittest.TestCase):
    def test_arm32_yuv(self):
        script = Path(__file__).with_name("ram") / "build-stock-yuv.sh"
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "probes"
            subprocess.run([script, os.environ["YUV_AOSP"], os.environ["YUV_OUT"], dest], check=True)
            for binary, runtime in (("standalone_yuv", b"standalone"), ("stock_yuv", b"Bionic")):
                with self.subTest(binary=binary):
                    payload = build(thumb=True, first_stage=True, extra=[
                        ("system", 0o40755, b""), ("system/bin", 0o40755, b""),
                        ("system/bin/probe", 0o100755, (dest / binary).read_bytes())])
                    log = run_guest(Path(os.environ["YUV_KERNEL"]), payload, 1024)
                    self.assertIn(b"ARM32 " + runtime + b" libyuv NEON BT.601 1024x600 verified", log)
                    self.assertIn(b"Android child exited cleanly", log)
