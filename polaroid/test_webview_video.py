"""Exercise the local VP9 fixture and the real JS event handler without a guest."""
import json
import math
import shutil
import struct
import subprocess
import tempfile
import unittest

from android.build_webview_probe import SOURCE, video_fixture


class WebVideoTest(unittest.TestCase):
    @unittest.skipUnless(all(shutil.which(x) for x in ("node", "java", "javac")), "requires Node and JDK")
    def test_inline_player(self):
        with tempfile.TemporaryDirectory() as work:
            subprocess.run(["javac", "-d", work, SOURCE / "Loopback.java", SOURCE / "LoopbackTest.java"],
                           check=True)
            page = subprocess.check_output(["java", "-ea", "-cp", work, "org.mid4x10.webprobe.LoopbackTest",
                                            SOURCE / "video.js"])
        script = (SOURCE / "video.js").read_bytes() + b"(null,true,true,false,false,false,true)"
        self.assertEqual(page, b"<!doctype html><body><script>" + script + b"</script></body>")
        subprocess.run(["node", "--check"], input=script, check=True)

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
        tagged = video_fixture(srgb=True)
        self.assertEqual(assets["video.js"], tagged["video.js"])

        def packets(data):
            return json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries",
                "stream=color_space,color_range,color_primaries,color_transfer:packet=pts_time,data_hash",
                "-show_data_hash", "sha256", "-of", "json", "pipe:0"], input=data))

        original = packets(payload)
        explicit = packets(tagged["fixture.webm"])
        self.assertEqual(explicit["streams"], [dict(color_space="smpte170m", color_range="tv",
                                                     color_primaries="bt709", color_transfer="iec61966-2-1")])
        self.assertEqual(len(original["packets"]), 8)
        for packet in original["packets"]:
            self.assertRegex(packet["data_hash"], r"^SHA256:[0-9a-f]{64}$")
        self.assertEqual(explicit["packets"], original["packets"])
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

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_video_opus_fixture(self):
        encoders = subprocess.check_output(["ffmpeg", "-v", "error", "-encoders"])
        if b"libvpx-vp9" not in encoders or b"libopus" not in encoders:
            self.skipTest("requires libvpx VP9 and libopus")
        payload = video_fixture(srgb=True, opus=True)["fixture.webm"]
        self.assertEqual(payload, video_fixture(srgb=True, opus=True)["fixture.webm"])
        demux = ["-v", "error", "-threads", "1", "-fflags", "+noparse+nofillin"]

        def video_packets(data):
            return json.loads(subprocess.check_output([
                "ffprobe", *demux, "-select_streams", "v", "-show_entries",
                "stream=codec_name,color_primaries,color_transfer:packet=pts_time,data_hash",
                "-show_data_hash", "sha256", "-of", "json", "pipe:0"], input=data))

        video = video_packets(payload)
        self.assertEqual(video, video_packets(video_fixture(srgb=True)["fixture.webm"]))
        self.assertEqual([float(p["pts_time"]) for p in video["packets"]], [i / 2 for i in range(8)])
        audio = json.loads(subprocess.check_output([
            "ffprobe", *demux, "-select_streams", "a", "-show_entries",
            "stream=codec_name,sample_rate,channels:format=duration", "-of", "json", "pipe:0"], input=payload))
        self.assertEqual(audio["streams"], [dict(codec_name="opus", sample_rate="48000", channels=1)])
        self.assertAlmostEqual(float(audio["format"]["duration"]), 4, delta=0.02)
        pcm = subprocess.check_output(["ffmpeg", *demux, "-xerror", "-i", "pipe:0",
                                       "-map", "0:a:0", "-f", "s16le", "pipe:1"], input=payload)
        samples = struct.unpack("<192000h", pcm)
        # Each 100 ms window contains an integer number of cycles at both pitches.
        # Compare amplitudes without assuming the lossy codec preserves phase.
        for start in range(0, len(samples), 4800):
            block = samples[start:start + 4800]
            for hz in (440, 880):
                phase = math.tau * hz / 48000
                power = sum(sum(x * trig(i * phase) for i, x in enumerate(block)) ** 2
                            for trig in (math.sin, math.cos))
                amplitude = 2 * math.sqrt(power) / len(block)
                if hz == (440 if start < 96000 else 880):
                    self.assertGreater(amplitude, 3000)
                else:
                    self.assertLess(amplitude, 300)

    @unittest.skipUnless(all(shutil.which(x) for x in ("ffmpeg", "javac", "java")), "requires FFmpeg and JDK")
    def test_window_diagnostics(self):
        if b"libvpx-vp9" not in subprocess.check_output(["ffmpeg", "-v", "error", "-encoders"]):
            self.skipTest("requires libvpx VP9")
        payload = video_fixture()["fixture.webm"]
        # Independently transform decoded video, including the second tile order.
        filters = {"OK": "null", "SWAP_RB": "format=gbrp,shuffleplanes=0:2:1",
                   "SWAP_UV": "swapuv", "FULL_RANGE": "scale=in_range=full",
                   "BT709": "scale=in_color_matrix=bt709", "FLIP_X": "hflip", "FLIP_Y": "vflip",
                   "ROTATE_180": "vflip,hflip", "QUARTER_TURN": "transpose=clock",
                   "LUMA_ONLY": "hue=s=0", "GRAY": "hue=s=0,negate",
                   "COLOR_DRIFT": "format=rgb24,colorchannelmixer=rr=0.75:gg=0.75:bb=0.75",
                   "FOUR_OTHER": "negate", "REPEATED": "crop=80:96:0:0,split[a][b];[a][b]hstack",
                   "PATCHY": "hue=s=0,drawbox=x=10:y=6:w=20:h=12:c=white:t=fill"}
        samples = bytearray()
        for name, effect in filters.items():
            data = subprocess.check_output([
                "ffmpeg", "-v", "error", "-threads", "1", "-i", "pipe:0", "-filter_threads", "1",
                "-vf", effect + ",scale=64:64:flags=neighbor", "-threads", "1", "-pix_fmt", "argb", "-f", "rawvideo", "pipe:1"],
                input=payload)
            self.assertEqual(len(data), 8 * 64 * 64 * 4)
            samples.extend(data)
        with tempfile.TemporaryDirectory() as out:
            subprocess.run(["javac", "-d", out, SOURCE / "Tiles.java", SOURCE / "TilesTest.java"], check=True)
            subprocess.run(["java", "-ea", "-cp", out, "org.mid4x10.webprobe.TilesTest", *filters],
                           input=samples, check=True)

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_video_events(self):
        subprocess.run(["node", "--single-threaded", SOURCE / "test_video.js"], check=True)
