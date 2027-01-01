"""Private log boundaries, Android identities and LMKD counter regressions."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from check_web_pressure import measure
from test_webview_probe import STAMP, WINDOW_ROWS, frame_window_trace


CONSOLE = b"init: ... started service 'lmkd' has pid 42\n"
KILL = (STAMP + b"lmkd 42 42 I lowmemorykiller: Kill 'private-victim' (71), uid 10092, "
        b"oom_score_adj 925 to free 350kB rss, 200kB anon rss, 40kB swap, 0kB dmabuf_pss, "
        b"0kB dmabuf_rss; reason: low watermark is breached\n")


def peer():
    trace, callback, first, last = frame_window_trace()
    diag = STAMP + b"10075 182 182 I MidVideoDiag: "
    trace = trace.replace(callback, b"").replace(last, diag + b"OPUS_MEDIA_ACTIVE\n" + last)
    return trace.replace(WINDOW_ROWS[-1], diag + b"HTTP_PEER_PLAYED\n" + diag + b"OPUS_DECODED\n" + WINDOW_ROWS[-1])


class WebPressureTest(unittest.TestCase):
    def test_intervals(self):
        other = KILL.replace(b"(71)", b"(72)").replace(b"200kB", b"100kB")
        late = KILL.replace(b"(71)", b"(73)")
        watchdog = STAMP + b"lmkd 42 51 W lowmemorykiller: lmkd watchdog killed process 71, oom_score_adj 925\n"
        log = peer().replace(WINDOW_ROWS[5], KILL + watchdog + other + WINDOW_ROWS[5])
        log = log.replace(WINDOW_ROWS[-1], late + WINDOW_ROWS[-1])
        self.assertEqual(measure(CONSOLE, (KILL + log + KILL).replace(b"\n", b"\r\n")), {
            "boot_completed_to_provider": {"kills": 2, "anon_rss_kib": 300},
            "provider_to_vp9_ready": {"kills": 0, "anon_rss_kib": 0},
            "vp9_ready_to_pass": {"kills": 1, "anon_rss_kib": 200},
        })

    def test_identity_and_integrity(self):
        log = peer().replace(WINDOW_ROWS[6], KILL + WINDOW_ROWS[6])
        for bad in (b"", CONSOLE * 2, CONSOLE.replace(b"42", b"43"),
                    CONSOLE + b"init: Service 'lmkd' (pid 42) exited"):
            with self.assertRaises(ValueError):
                measure(bad, log)
        for old, new in ((b"lmkd 42", b"10075 42"), (b"42 42 I", b"42 43 I"),
                         (b"200kB", b"400kB"), (b"anon rss", b"missing"), (KILL, KILL * 2),
                         (b"org.mid4x10.webprobe", b"org.example.fake"),
                         (b"182 182 I MidWebVideo: VP9_READY", b"182 183 I MidWebVideo: VP9_READY"),
                         (b"PASS VP9_WEBM_WINDOW", b"FAIL pixels"), (b"HTTP_PEER_PLAYED", b"HTTP_206_COMPLETE")):
            with self.subTest(field=old), self.assertRaises(ValueError):
                measure(CONSOLE, log.replace(old, new))

    def test_private_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            console, older, newer = path / "console", path / "older", path / "newer"
            console.write_bytes(CONSOLE)
            before, after = peer().split(WINDOW_ROWS[6])
            older.write_bytes(before + KILL)
            newer.write_bytes(WINDOW_ROWS[6] + after)
            script = Path(__file__).with_name("check_web_pressure.py")
            for files, code in (((older, newer), 0), ((newer, older), 2)):
                proc = subprocess.run([sys.executable, "-B", script, console, *files], capture_output=True)
                self.assertEqual(proc.returncode, code)
                self.assertNotIn(b"private-victim", proc.stdout + proc.stderr)
                if not code:
                    self.assertEqual(json.loads(proc.stdout)["provider_to_vp9_ready"],
                                     {"kills": 1, "anon_rss_kib": 200})
