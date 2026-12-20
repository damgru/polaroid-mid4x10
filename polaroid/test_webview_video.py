"""Exercise the local VP9 fixture and the real JS event handler without a guest."""
import json
import shutil
import subprocess
import unittest

from android.build_webview_probe import SOURCE, video_fixture


class WebVideoTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_video_fixture(self):
        if b"libvpx-vp9" not in subprocess.check_output(["ffmpeg", "-v", "error", "-encoders"]):
            self.skipTest("requires libvpx VP9")
        assets = video_fixture()
        self.assertEqual(assets, video_fixture())
        self.assertEqual(assets["video.js"], (SOURCE / "video.js").read_bytes())
        payload = assets["fixture.webm"]
        self.assertLess(len(payload), 32768)
        probe = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-threads", "1", "-show_entries",
            "stream=codec_name,width,height,color_range,color_space:format=duration:frame=pts_time",
            "-of", "json", "pipe:0"], input=payload))
        self.assertEqual(probe["streams"], [dict(codec_name="vp9", width=160, height=96,
                                                  color_range="tv", color_space="smpte170m")])
        self.assertEqual(float(probe["format"]["duration"]), 4)
        self.assertEqual([float(frame["pts_time"]) for frame in probe["frames"]], [i / 2 for i in range(8)])
        rgb = subprocess.check_output(["ffmpeg", "-v", "error", "-threads", "1", "-i", "pipe:0",
                                       "-threads", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
                                      input=payload)
        colors = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0))
        for frame in range(8):
            for tile in range(4):
                x, y = 40 + 80 * (tile % 2), 24 + 48 * (tile // 2)
                offset = 3 * ((frame * 96 + y) * 160 + x)
                expected = colors[(tile + frame // 4) % 4]
                self.assertEqual(len(rgb[offset:offset+3]), 3)
                for actual, ref in zip(rgb[offset:offset+3], expected):
                    self.assertLessEqual(abs(actual - ref), 14)

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_video_events(self):
        subprocess.run(["node", "--single-threaded", SOURCE / "test_video.js"], check=True)
