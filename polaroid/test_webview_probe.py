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
