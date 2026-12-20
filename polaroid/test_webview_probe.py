"""Synthetic uid/threadtime evidence and output-directory guards for the WebView probe."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from android.build_webview_probe import build
from check_webview_probe import passed


STAMP = b"01-02 01:02:03.123456  "
LAUNCH = (STAMP + b"1000   98   99 I am_proc_start: [0,182,10075,org.mid4x10.webprobe,"
          b"top-activity,{org.mid4x10.webprobe/org.mid4x10.webprobe.Probe}]\n")
ROWS = [STAMP + b"10075   182   182 I MidWebProbe: " + msg + b"\n" for msg in
        (b"START", b"PROVIDER com.android.webview", b"DOM_OK", b"PASS DOM_PIXELCOPY")]
LOG = LAUNCH + b"".join(ROWS)


class TestWebViewProbe(unittest.TestCase):
    def test_activity(self):
        self.assertTrue(passed(LOG))
        self.assertTrue(passed(LOG.replace(b"top-activity,", b"activity,")
                               .replace(b"/org.mid4x10.webprobe.", b"/.").replace(b"\n", b"\r\n")))
        for old, new in ((b".Probe}", b".Other}"), (b"[0,", b"[1,"), (b"top-activity", b"service"),
                         (b"1000 ", b"1001 "), (b"10075 ", b"10076 "),
                         (b"182   182", b"183   183"), (b"182   182", b"182   189"),
                         (b"DOM_OK", b"FAIL DOM"), (b"PASS DOM_PIXELCOPY", b"FAIL pixels")):
            with self.subTest(old=old):
                self.assertFalse(passed(LOG.replace(old, new)))

    def test_canvas_does_not_count_as_window_pixels(self):
        canvas = STAMP + b"10075   182   182 I MidWebCanvas: drawn=true committed=true canvas=MATCH\n"
        self.assertFalse(passed(LOG.replace(ROWS[-1], canvas)))
        self.assertFalse(passed(LOG.replace(b"PASS DOM_PIXELCOPY", b"FAIL pixels") + canvas))

    def test_async_activity_launch(self):
        for kind in (b"next-activity", b"next-top-activity"):
            trace = LOG.replace(b"top-activity", kind)
            self.assertTrue(passed(trace))
            self.assertFalse(passed(trace.replace(b".Probe}", b".Other}")))
            self.assertFalse(passed(trace.replace(ROWS[-1], b"")))
        for invalid in (b"next-service", b"next-next-activity", b"top-next-activity"):
            self.assertFalse(passed(LOG.replace(b"top-activity", invalid)))

    def test_missing_duplicate_reordered(self):
        for line in ROWS + [LAUNCH]:
            self.assertFalse(passed(LOG.replace(line, b"")))
            self.assertFalse(passed(LOG + line))
        self.assertFalse(passed(LAUNCH + b"".join(reversed(ROWS))))
        self.assertFalse(passed(ROWS[0] + LAUNCH + b"".join(ROWS[1:])))

    def test_crash_and_anr(self):
        for event in (b"am_crash: [182,0,", b"am_anr: [0,182,", b"am_anr  : [0,182,"):
            self.assertFalse(passed(LOG + event + b"org.mid4x10.webprobe,"))
            self.assertTrue(passed(LOG + event + b"org.mid4x10.webprobe.other,"))

    def test_cli_no_payload(self):
        with tempfile.TemporaryDirectory() as temp:
            start, end = Path(temp) / "start", Path(temp) / "end"
            start.write_bytes(b"private-sentinel\n" + LAUNCH)
            end.write_bytes(b"".join(ROWS))
            script = Path(__file__).with_name("check_webview_probe.py")
            for files, code in (((start, end), 0), ((end, start), 2)):
                result = subprocess.run([sys.executable, "-B", script, *files], capture_output=True)
                self.assertEqual(result.returncode, code)
                self.assertNotIn(b"private-sentinel", result.stdout + result.stderr)

    def test_build_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            aosp = root / "aosp"
            product = root / "out/target/product/mid4x10"
            aosp.mkdir()
            product.mkdir(parents=True)
            existing = root / "existing"
            existing.mkdir()
            link = root / "link"
            link.symlink_to(root / "missing")
            with self.assertRaises(FileExistsError):
                build(aosp, product, existing)
            for path in (aosp / "app", root / "out/app", product / "app", link):
                with self.assertRaises(ValueError):
                    build(aosp, product, path)
                self.assertFalse(path.exists())


VIDEO_BOOT = STAMP + b"1000 98 99 I UserController: Finished processing BOOT_COMPLETED for u0\n"
VIDEO_TRIGGER = STAMP + b"shell 163 163 I VMcheck : starting web video probe after BOOT_COMPLETED\n"
VIDEO_CREATE = (STAMP + b"1000 98 191 I wm_create_activity: [0,123,5,org.mid4x10.webprobe/.Probe,"
                b"org.mid4x10.webprobe.VIDEO,NULL,NULL,268435456]\n")
VIDEO_MAIN = STAMP + b"10075 182 182 I MidWebVideo: "
VIDEO_ROWS = [VIDEO_BOOT, VIDEO_TRIGGER, VIDEO_CREATE, LAUNCH] + [VIDEO_MAIN + msg + b"\n" for msg in (
    b"START", b"PROVIDER com.android.webview", b"VP9_READY", b"FRAME_FIRST", b"TIME_ADVANCED",
    b"FRAME_LAST", b"ENDED", b"PASS VP9_WEBM_CANVAS")]
VIDEO = b"".join(VIDEO_ROWS)


class TestWebVideoProbe(unittest.TestCase):
    def test_explicit_activity(self):
        for kind in (b"next-activity", b"activity", b"top-activity", b"next-top-activity"):
            trace = VIDEO.replace(b"top-activity,", kind + b",")
            self.assertTrue(passed(trace, video=True))
            self.assertTrue(passed(trace.replace(b"shell", b"2000").replace(b"\n", b"\r\n")
                                   .replace(b"/.Probe,", b"/org.mid4x10.webprobe.Probe,")
                                   .replace(b"/org.mid4x10.webprobe.Probe}", b"/.Probe}"), video=True))
        self.assertFalse(passed(VIDEO))
        self.assertFalse(passed(LOG, video=True))
        self.assertTrue(passed(LOG, video=False))

    def test_playback_order(self):
        for row in VIDEO_ROWS:
            self.assertFalse(passed(VIDEO.replace(row, b""), video=True))
            self.assertFalse(passed(VIDEO + row, video=True))
        for a, b in zip(VIDEO_ROWS, VIDEO_ROWS[1:]):
            self.assertFalse(passed(VIDEO.replace(a + b, b + a), video=True))

    def test_identity(self):
        for old, new in ((b"for u0", b"for u1"), (b"shell", b"root"), (b"1000 98 191", b"1000 97 191"),
                         (b"[0,123", b"[1,123"), (b"[0,182", b"[1,182"), (b"/.Probe,", b"/.Other,"),
                         (b".VIDEO,", b".WEB,"), (b".Probe}", b".Fake}"), (b"top-activity", b"service"),
                         (b"10075 182 182 I", b"10076 182 182 I"), (b"10075 182 182 I", b"10075 183 183 I"),
                         (b"10075 182 182 I", b"10075 182 189 I"), (b"182 I MidWebVideo", b"182 D MidWebVideo"),
                         (b"com.android.webview", b"org.other.webview"), (b"MidWebVideo", b"MidWebProbe"),
                         (b"FRAME_LAST", b"FAIL frame"), (b"VP9_WEBM_CANVAS", b"DOM_PIXELCOPY")):
            with self.subTest(old=old, new=new):
                self.assertFalse(passed(VIDEO.replace(old, new, 1), video=True))

    def test_mixed_or_failed(self):
        for row in (ROWS[0], VIDEO_MAIN + b"FAIL timeout\n", STAMP + b"10076 42 43 E MidWebVideo: FAIL\n",
                    STAMP + b"10075 182 182 I MidWebCanvas: drawn=true\n",
                    b"am_anr  : [0,182,org.mid4x10.webprobe,", b"am_crash: [182,0,org.mid4x10.webprobe,",
                    VIDEO_CREATE.replace(b".VIDEO,", b".OTHER,"), LAUNCH.replace(b"10075", b"110075")):
            self.assertFalse(passed(VIDEO + row, video=True))
        self.assertTrue(passed(VIDEO + b"am_anr: [0,182,org.mid4x10.webprobe.other,", video=True))

    def test_video_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            start, end = Path(temp) / "start", Path(temp) / "end"
            start.write_bytes(b"private-sentinel\n" + b"".join(VIDEO_ROWS[:5]))
            end.write_bytes(b"".join(VIDEO_ROWS[5:]))
            script = Path(__file__).with_name("check_webview_probe.py")
            for files, code in (((start, end), 0), ((end, start), 2)):
                result = subprocess.run([sys.executable, "-B", script, "--video", *files], capture_output=True)
                self.assertEqual(result.returncode, code)
                self.assertNotIn(b"private-sentinel", result.stdout + result.stderr)
                if code == 0:
                    self.assertEqual(result.stdout, b"PASS VP9_WEBM_CANVAS\n")
