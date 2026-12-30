"""Resumed AAudio callback counters must agree with the consumed six-second window."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from check_web_callback import measure
from test_web_feed import FEED, FIRST, LAST, STAMP, TIMEOUT, WORKER
from test_web_input import sample, trace


STOP = WORKER + b"D AAudio  : AAudioStream_requestStop(s#2) called\n"
ROW = (STAMP + b"10047 124 326 I AAudio  : MidCallback stream=2 rate=48000 channels=1 bytes=4 "
       b"frames=288000 first=1 last=244511 longest=52513 blocks=ff800000001ff80 calls=71\n")


def fixture(row=ROW):
    pcm = trace(52513, 0xff800000001ff80, 1, 244511).replace(b"channels=2", b"channels=1")
    return sample(pcm).replace(STOP, row + STOP)


class WebCallbackTest(unittest.TestCase):
    def test_resumed_worker(self):
        log = fixture().replace(FIRST, ROW.replace(b"stream=2", b"stream=1") + FIRST)
        result = measure(log.replace(b"\n", b"\r\n"))
        callback = result["callback"]
        self.assertEqual(callback["stream"], 2)
        self.assertEqual(callback["calls"], 71)
        for key in ("rate", "channels", "bytes", "frames", "first", "last", "longest", "blocks"):
            self.assertEqual(callback[key], result["input"][key])
        self.assertEqual(measure(fixture(ROW.replace(b" 326 ", b" 245 "))), result)

    def test_stereo_pcm16(self):
        log = fixture().replace(b"channels=1 bytes=4", b"channels=2 bytes=2")
        callback = measure(log)["callback"]
        self.assertEqual((callback["channels"], callback["bytes"]), (2, 2))

    def test_identity_count_and_matching_pcm(self):
        for old, new in ((b"10047", b"10048"), (b"124", b"125"), (b"326", b"124"), (b"326", b"0"),
                         (b"stream=2", b"stream=1"), (b"calls=71", b"calls=0"),
                         (b"calls=71", b"calls=288001"), (b"48000", b"44100"), (b"channels=1", b"channels=2"),
                         (b"bytes=4", b"bytes=2"), (b"frames=288000", b"frames=287999"),
                         (b"first=1", b"first=0"), (b"244511", b"244512"), (b"52513", b"52512"),
                         (b"ff800000001ff80", b"ff800000001ff00")):
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                measure(fixture(ROW.replace(old, new)))

    def test_phase_and_ambiguity(self):
        with self.assertRaises(ValueError):
            measure(fixture().replace(b"s#2", b"s#2147483648").replace(
                b"stream=2", b"stream=2147483648"))
        bare = fixture(b"")
        for log in (bare, fixture(ROW * 2), fixture(ROW + ROW.replace(b"calls=", b"bad=")),
                    bare.replace(FIRST, FIRST + ROW), bare.replace(STOP, STOP + ROW),
                    bare.replace(LAST, LAST + ROW), fixture().replace(LAST, TIMEOUT)):
            with self.assertRaises(ValueError):
                measure(log)

    def test_exit_status(self):
        def clean(longest, *, mixer_gap=False):
            row = (ROW.split(b"first=")[0] +
                   f"first=0 last=287999 longest={longest} blocks=000000000000000 calls=71\n".encode())
            pcm = trace(longest).replace(b"channels=2", b"channels=1")
            log = sample(pcm).replace(STOP, row + STOP)
            if mixer_gap:
                return log
            return re.sub(rb"silence=(5|15|25) other=0",
                          lambda m: f"silence={int(m[1])-4} other=4".encode(), log)

        drop = STAMP + b"1041 42 79 W AHAL_StreamAlsaMonoPipe: transfer: sink 0 incomplete data sent, dropping 4096 frames\n"
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "console"
            for log, args, code in ((clean(4799), [], 0), (clean(4800), [], 1), (fixture(), [], 1),
                                    (clean(0, mixer_gap=True), [], 1),
                                    (clean(0).replace(FEED[0], drop + FEED[0]), [], 1),
                                    (clean(0).replace(LAST, TIMEOUT), ["--diagnose-timeout"], 1)):
                path.write_bytes(log)
                result = subprocess.run([sys.executable, "-B", Path(__file__).with_name("check_web_callback.py"),
                                         *args, path], capture_output=True, timeout=10)
                self.assertEqual(result.returncode, code)
                self.assertEqual(json.loads(result.stdout), measure(log, timeout=bool(args)))
