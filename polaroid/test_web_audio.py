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

        server = b"init: ... started service 'audioserver' has pid 35\n"
        prefix = b"12-21 07:51:03.123456 1041 35 71 I AudioFlinger: MidTone "
        begin = prefix + b"begin frames=0 low=0 high=0 silence=0 other=0\n"
        progress = prefix + b"progress frames=44100 low=5 high=0 silence=4 other=1\n"
        end = prefix + b"standby frames=52921 low=5 high=2 silence=4 other=1\n"
        trace = begin + progress + end

        def check(rows):
            return measure(server + before + good.replace(stop, rows + stop) + after, mixer=True)

        self.assertEqual(check(trace)["mixer"], dict(frames=52921, low=5, high=2, silence=4, other=1,
                                                    partial_frames=1))
        for bad in (trace + end, begin + end, progress + end, begin + progress, trace + trace,
                    trace.replace(b" 35 ", b" 36 "), trace.replace(b"52921", b"52919"),
                    trace.replace(end, end.replace(b" 71 ", b" 72 ")),
                    trace.replace(b"low=5 high=2", b"low=4 high=3"),
                    trace + b"MidTone unsupported or failed write\n"):
            with self.assertRaises(ValueError):
                check(bad)
