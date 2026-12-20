"""Host smoke test for the unsigned AVC fixture."""
import shutil
import subprocess
import unittest

from android.build_codec_probe import fixture


@unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
class CodecProbeTest(unittest.TestCase):
    def test_synthetic_stream(self):
        codecs = subprocess.check_output(["ffmpeg", "-v", "error", "-encoders"])
        if b" libx264 " not in codecs:
            self.skipTest("requires libx264")
        data = fixture()
        self.assertEqual(list(data), ["sps", "pps", "frame0", "frame1", "frame2", "frame3"])
        for blob, kind in zip(data.values(), (7, 8, 5, 1, 1, 1)):
            self.assertEqual(blob[:4], b"\0\0\0\1")
            self.assertEqual(blob[4] & 31, kind)
