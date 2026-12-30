"""Synthetic resumed Opus stream with per-second AudioFlinger feed decisions."""
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from check_web_feed import measure


STAMP = b"12-21 07:51:03.123456 "
MAIN = STAMP + b"10047 124 124 I "
WORKER = STAMP + b"10047 124 245 "
MIXER = STAMP + b"1041 35 71 I AudioFlinger: "
HAL = STAMP + b"1041 42 79 D AHAL_StreamAlsaMonoPipe: teardownIo: closing PCM devices\n"
FIRST = MAIN + b"MidWebVideo: WINDOW_FIRST\n"
LAST = MAIN + b"MidWebVideo: WINDOW_LAST\n" + MAIN + b"MidVideoDiag: OPUS_DECODED\n"
TIMEOUT = MAIN + b"MidWebVideo: FAIL timeout\n"
FEED = [MIXER + f"MidFeed second={s} port=9 rate=48000 mixed=10 short=1 empty=2 partial=1\n".encode()
        for s in range(1, 7)]
FEED[-1] = MIXER + b"MidFeed second=6 port=9 rate=48000 mixed=0 short=0 empty=0 partial=0\n"
STANDBY = MIXER + b"MidTone standby frames=264610 low=15 high=20 silence=25 other=0\n"


def fixture():
    trace = MIXER + b"MidSink rate=44100 format=0x1 channels=2 size=4 requested=16384 written=16384 pipe=0\n"
    trace += MIXER + b"MidTone begin frames=0 low=0 high=0 silence=0 other=0\n"
    for i, (low, high) in enumerate([(9, 0), (15, 0), (15, 10), (15, 20), (15, 20), (15, 20)], 1):
        trace += MIXER + (f"MidTone progress frames={i*44100} low={low} high={high} "
                          f"silence={i*10-low-high} other=0\n").encode()
    return (b"init: ... started service 'audioserver' has pid 35\n"
            b"init: ... started service 'vendor.audio-hal-aidl' has pid 42\n"
            + MAIN + b"MidWebVideo: START\n" + FIRST
            + WORKER + b"I AAudio  : AAudioStreamBuilder_openStream() got Legacy, devIds = [2], perf = NO, burst = 4462\n"
            + WORKER + b"I AAudio  : AAudioStreamBuilder_openStream() returns 0 = AAUDIO_OK for s#2 ----\n"
            + WORKER + b"D AAudio  : AAudioStream_requestStart(s#2) returned 0 ----\n"
            + MAIN + b"MidVideoDiag: OPUS_MEDIA_ACTIVE\n" + trace
            + WORKER + b"D AAudio  : AAudioStream_requestStop(s#2) called\n"
            + WORKER + b"D AudioTrack: stop(9): called with 215812 frames delivered\n"
            + STANDBY + b"".join(FEED) + HAL + MAIN + b"MidWebVideo: ENDED\n" + LAST)


class WebFeedTest(unittest.TestCase):
    def test_silence_deltas_and_quiet_tail(self):
        log = fixture().replace(FIRST, FEED[0] + FIRST)
        report = measure(log.replace(b"\n", b"\r\n"))
        self.assertEqual(report["mixer"]["minimum_interior_silence_ms"], 400)
        self.assertEqual(report["feed"]["port"], 9)
        self.assertEqual(report["feed"]["rate"], 48000)
        seconds = report["feed"]["seconds"]
        self.assertEqual([s["silence_ms"] for s in seconds], [100, 400, 0, 0, 1000, 1000])
        self.assertEqual(seconds[1], dict(second=2, silence_ms=400, mixed=10, short=1, empty=2, partial=1))
        self.assertEqual(seconds[-1], dict(second=6, silence_ms=1000, mixed=0, short=0, empty=0, partial=0))

    def test_feed_integrity(self):
        log = fixture()
        for old, new in ((b"1041 ", b"1042 "), (b" 35 ", b" 36 "), (b" 71 ", b" 73 "),
                         (b"port=9", b"port=10"), (b"port=9", b"port=-1"), (b"48000", b"44100"),
                         (b"short=1", b"short=11"), (b"empty=2", b"empty=-2"),
                         (b"partial=1", b"partial=4294967296"), (b"second=1", b"second=2")):
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                measure(log.replace(FEED[0], FEED[0].replace(old, new)))
        for bad in (log.replace(FEED[0], b""), log.replace(FEED[0], FEED[0] * 2),
                    log.replace(FEED[0] + FEED[1], FEED[1] + FEED[0]),
                    log.replace(STANDBY + FEED[0], FEED[0] + STANDBY),
                    log.replace(FEED[-1] + HAL, HAL + FEED[-1]), log.replace(b"stop(9)", b"stop(7)"),
                    log.replace(b"port=9", b"port=0"), log.replace(b"port=9", b"port=8"),
                    log.replace(b"mixed=10 short=1", b"mixed=0 short=0"),
                    log.replace(b"silence=5", b"silence=4"), log.replace(LAST, TIMEOUT)):
            with self.assertRaises(ValueError):
                measure(bad)

    def test_gap_exit_and_foreign_stream(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "console"
            path.write_bytes(fixture())
            result = subprocess.run([sys.executable, "-B", Path(__file__).with_name("check_web_feed.py"),
                                     path], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(json.loads(result.stdout)["feed"]["seconds"][1]["silence_ms"], 400)
        with self.assertRaises(ValueError):
            measure(fixture().replace(b"stop(9)", b"stop(0)"))

    def without_gaps(self):
        # Move the four inner zero blocks to unknown content, isolating the
        # timeout exit code from the independent gap failure.
        clean = re.sub(rb"silence=(5|15|25) other=0",
                       lambda m: f"silence={int(m[1])-4} other=4".encode(), fixture())
        return clean

    def test_loss_without_mid_clip_silence(self):
        from check_web_audio import measure as audio
        drop = STAMP + b"1041 42 79 W AHAL_StreamAlsaMonoPipe: transfer: sink 0 incomplete data sent, dropping 4096 frames\n"
        log = self.without_gaps().replace(FEED[0], drop + FEED[0])
        with self.assertRaisesRegex(ValueError, "additional HAL loss"):
            audio(log, hal=True)
        with self.assertRaises(ValueError):
            measure(log.replace(b" 42 79 W", b" 42 80 W"))
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "console"
            path.write_bytes(log)
            result = subprocess.run([sys.executable, "-B", Path(__file__).with_name("check_web_feed.py"),
                                     path], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertEqual(report["mixer"]["minimum_interior_silence_ms"], 0)
        self.assertEqual(report["hal"]["reported_dropped_frames"], 4096)

    def test_timeout_remains_failure(self):
        log = self.without_gaps().replace(LAST, TIMEOUT)
        with self.assertRaises(ValueError):
            measure(fixture(), timeout=True)
        report = measure(log, timeout=True)
        self.assertEqual(report["failure"], "timeout before final window")
        self.assertEqual(report["mixer"]["minimum_interior_silence_ms"], 0)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "console"
            path.write_bytes(log)
            result = subprocess.run([sys.executable, "-B", Path(__file__).with_name("check_web_feed.py"),
                                     "--diagnose-timeout", path], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(json.loads(result.stdout), report)
