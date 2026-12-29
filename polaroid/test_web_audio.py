"""The first paused stream must not satisfy the resumed-stream measurement."""
import unittest
from check_web_audio import measure


class WebAudioTest(unittest.TestCase):
    def test_resume_only(self):
        stamp = b"12-21 07:51:03.123456 10047 124 "
        main = stamp + b"124 I "
        worker = stamp + b"245 "
        burst = worker + b"I AAudio  : AAudioStreamBuilder_openStream() got Legacy, devIds = [2], perf = NO, burst = 16\n"
        opened = worker + b"I AAudio  : AAudioStreamBuilder_openStream() returns 0 = AAUDIO_OK for s#2 ----\n"
        start = worker + b"D AAudio  : AAudioStream_requestStart(s#2) returned 0 ----\n"
        stop = worker + b"D AAudio  : AAudioStream_requestStop(s#2) called\n"
        count = worker + b"D AudioTrack: stop(9): called with 48 frames delivered\n"
        callback = main + b"MidVideoDiag: OPUS_MEDIA_ACTIVE\n"
        first = main + b"MidWebVideo: WINDOW_FIRST\n"
        before = main + b"MidWebVideo: START\n" + burst + opened + start + stop + count + first
        after = main + b"MidWebVideo: WINDOW_LAST\n" + main + b"MidVideoDiag: OPUS_DECODED\n"
        good = burst + opened + start + stop + count
        self.assertEqual(measure(before + good + after),
                         dict(burst_frames=16, released_frames=48, media_callback=False))
        self.assertTrue(measure(before + good.replace(stop, callback + stop) + after)["media_callback"])
        for bad in (b"", good + count, good + count.replace(b"245 ", b"246 "),
                    good.replace(start, start.replace(b"s#2", b"s#3")),
                    good.replace(count, count.replace(b"245 ", b"246 ")), good.replace(stop, b""),
                    good.replace(start, b"") + start, good.replace(b"48 frames", b"0 frames"),
                    good + worker + b"E AudioTrack: failure\n"):
            with self.assertRaises(ValueError):
                measure(before + bad + after)
