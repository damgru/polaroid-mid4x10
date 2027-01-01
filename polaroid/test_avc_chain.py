"""Run the ARM libavc gralloc path on clean and altered final P pictures."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


SMOKE = Path(__file__).resolve().parent / "ram/bionic_smoke.py"
# Mutate one byte of the final I_PCM payload. Preserve the slice header,
# trailing skip run, frame number and access unit length.
ALTER = """
import runpy, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).parent))
import h264_frame
original = h264_frame.predicted
def altered(index=1):
    picture = original(index)
    if index == 31:
        offset = picture.index(bytes([222]) * 256)
        picture = picture[:offset] + bytes([221]) + picture[offset + 1:]
    return picture
h264_frame.predicted = altered
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class AvcChainTest(unittest.TestCase):
    def test_requires_decoder(self):
        result = subprocess.run([sys.executable, "-B", SMOKE, ".", ".", "--avc-chain"],
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--avc-chain requires --avc", result.stderr)

    @unittest.skipUnless(all(os.getenv(k) for k in ("AVC_AOSP", "AVC_PRODUCT", "AVC_BUILD",
                                                   "AVC_MESA", "AVC_ALLOC", "AVC_PROBE")),
                         "requires ARM runtime, kernel modules and gralloc probes")
    def test_gralloc_readback(self):
        build = Path(os.environ["AVC_BUILD"])
        args = [SMOKE, os.environ["AVC_AOSP"], build / "arch/arm/boot/zImage",
                "--product", os.environ["AVC_PRODUCT"], "--first-stage", "--display", build,
                "--dma-heap", "--mesa", os.environ["AVC_MESA"], "--minigbm", os.environ["AVC_ALLOC"],
                "--gralloc", "--allocator", "--atomic", "--avc", os.environ["AVC_PROBE"], "--avc-chain"]
        marker = b"AOSP libavc verified 32 H264 pictures and timestamps in gralloc NV12"
        clean = subprocess.run([sys.executable, "-B", *args], capture_output=True, timeout=180)
        self.assertEqual(clean.returncode, 0, clean.stderr[-1200:])
        self.assertIn(marker, clean.stdout)
        changed = subprocess.run([sys.executable, "-B", "-c", ALTER, *args],
                                 capture_output=True, timeout=180)
        self.assertNotEqual(changed.returncode, 0)
        self.assertIn(b"AVC failure line", changed.stderr)
        self.assertIn(b"chain_planes", changed.stderr)
        self.assertNotIn(marker, changed.stdout + changed.stderr)
