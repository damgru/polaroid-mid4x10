"""The first paused stream must not satisfy the resumed-stream measurement."""
import unittest
from check_web_audio import measure


class WebAudioTest(unittest.TestCase):
    def test_bracketed_silence_excludes_edges_and_tail(self):
        from check_web_audio import mixer_report

        def sample(*rows):
            trace = b""
            for i, (low, high, silence) in enumerate(rows):
                kind = "begin" if not i else "standby" if i == len(rows) - 1 else "progress"
                frames = i * 44100 if kind != "standby" else (i - 1) * 44100 + 4410
                trace += (f"12-21 07:51:03.123456 1041 35 71 I AudioFlinger: MidTone {kind} "
                          f"frames={frames} low={low} high={high} silence={silence} other=0\n").encode()
            return mixer_report(trace, b"35", gaps=True)["minimum_interior_silence_ms"]

        # Two zeros in the first interval and five in the last tone interval
        # cannot safely be classified. The final eleven are entirely tail.
        self.assertEqual(sample((0, 0, 0), (8, 0, 2), (14, 0, 6), (14, 5, 11),
                                (14, 5, 21), (14, 5, 22)), 400)
        self.assertEqual(sample((0, 0, 0), (8, 0, 2), (18, 0, 2), (18, 5, 7), (18, 5, 8)), 0)
        self.assertEqual(sample((0, 0, 0), (10, 0, 0), (10, 0, 10), (10, 1, 10)), 1000)
        with self.assertRaisesRegex(ValueError, "both test tones"):
            sample((0, 0, 0), (10, 0, 0), (10, 0, 1))
        with self.assertRaisesRegex(ValueError, "insufficient"):
            sample((0, 0, 0), (5, 5, 0), (5, 5, 1))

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
        sink = (prefix.removesuffix(b"MidTone ") +
                b"MidSink rate=44100 format=0x5 channels=2 size=8 requested=32768 written=16384 pipe=1\r\n")
        report = check(sink + trace)["mixer"]
        self.assertEqual(report["format"], "float")
        self.assertTrue(report["pipe"])
        direct = sink.replace(b"0x5", b"0x1").replace(b"size=8", b"size=4").replace(b"pipe=1", b"pipe=0")
        self.assertEqual(check(direct + trace)["mixer"]["format"], "pcm16")
        self.assertFalse(check(direct + trace)["mixer"]["pipe"])
        vendor = b"init: ... started service 'vendor.audio-hal-aidl' has pid 42\n"
        hal = b"12-21 07:51:03.123456 1041 42 79 D AHAL_"
        skip = hal + b"StreamPrimary: transfer: skipping transfer (4096 frames)\n"
        close = hal + b"StreamAlsaMonoPipe: teardownIo: closing PCM devices\n"

        def report_hal(rows):
            return measure(vendor + server + skip + before + good.replace(stop, rows + stop) + after,
                           hal=True)["hal"]

        self.assertEqual(report_hal(direct + trace + close)["reported_skips"], 0)
        self.assertEqual(report_hal(direct + begin + skip * 2 + progress + end + close),
                         dict(reported_skips=2, reported_skipped_frames=8192))
        for bad in (sink + trace + close, direct + trace, direct + trace + close * 2,
                    direct + trace + close + skip, direct + close + trace,
                    direct + trace + skip.replace(b" 79 ", b" 77 ") + close,
                    direct + trace + skip.replace(b" 42 ", b" 43 ") + close,
                    direct + trace + skip.replace(b"4096", b"60000") + close,
                    direct + trace + b"Error writing into ALSA\n" + close):
            with self.assertRaises(ValueError):
                report_hal(bad)

        drop = (hal.replace(b" D ", b" W ") +
                b"StreamAlsaMonoPipe: transfer: sink 0 incomplete data sent, dropping 4096 frames\r\n")
        timeout = main + b"MidWebVideo: ENDED\n" + main + b"MidWebVideo: FAIL timeout\n"
        rows = direct + begin + skip + drop * 2 + progress + end + close
        failed = vendor + server + before + good.replace(stop, rows + stop) + timeout
        result = measure(failed, timeout=True)
        self.assertIn("failure", result)
        self.assertEqual(result["hal"], dict(reported_skips=1, reported_skipped_frames=4096,
                                             reported_drops=2, reported_dropped_frames=8192))
        with self.assertRaises(ValueError):
            measure(failed, hal=True)
        with self.assertRaises(ValueError):
            report_hal(rows)
        for bad in (failed + after, failed.replace(b"ENDED", b"OTHER"),
                    failed.replace(drop, drop.replace(b" 79 ", b" 77 ")),
                    failed.replace(drop, drop.replace(b" 42 ", b" 41 ")),
                    failed.replace(drop, drop.replace(b"sink 0", b"sink 1")),
                    failed.replace(drop, drop.replace(b"4096", b"25000")),
                    failed.replace(close, close + drop)):
            with self.assertRaises(ValueError):
                measure(bad, timeout=True)

        for bad in (trace + sink, sink + sink + trace, sink.replace(b" 71 ", b" 72 ") + trace,
                    sink.replace(b"0x5", b"0x1") + trace, sink.replace(b"16384", b"16385") + trace,
                    sink.replace(b"16384", b"65536") + trace, sink.replace(b"16384", b"-5") + trace,
                    trace + b"MidTone rejected=1\n", trace + end, begin + end, progress + end, begin + progress, trace + trace,
                    trace.replace(b" 35 ", b" 36 "), trace.replace(b"52921", b"52919"),
                    trace.replace(end, end.replace(b" 71 ", b" 72 ")),
                    trace.replace(b"low=5 high=2", b"low=4 high=3"),
                    trace + b"MidTone unsupported or failed write\n"):
            with self.assertRaises(ValueError):
                check(bad)
