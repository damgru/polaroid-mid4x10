import unittest

from check_audio_create_track import report


PREFIX = b"01-01 02:21:23.652957  1041  382  2642 "
CALL = (PREFIX + b"I AudioFlinger: MidCreateTrack start=9000 total=100000/9000 policy=2000/10 "
        b"afWait=100/2 create=80000/6000 latency=350/90 threadWait=7/1 tail=105/8\n")
TIMEOUT = (PREFIX.replace(b"2642", b"455") + b"F TimeCheck: TimeCheck timeout for "
           b"IAudioFlinger::createTrack scheduled 02:21:09.221 on thread 2642\n")


class AudioCreateTrackTest(unittest.TestCase):
    def test_rotated_calls_and_independent_timeout(self):
        logs = [TIMEOUT + CALL, CALL.replace(b"start=9000", b"start=109000")]
        result = report(logs, 382)
        self.assertEqual(result["timecheck_timeouts"],
                         [{"worker_tid": 2642, "scheduled": "02:21:09.221"}])
        first, second = result["slow_calls"]
        self.assertEqual(second["start_us"], 109000)
        self.assertEqual(first["worker_tid"], 2642)
        self.assertEqual(first["wall_us"]["create"], 80000)
        self.assertEqual(first["wall_us"]["unmeasured"], 17438)
        self.assertEqual(first["cpu_us"]["unmeasured"], 2889)
        self.assertEqual(first["cpu_us"]["threadWait"], 1)
        with self.assertRaises(ValueError):
            report(reversed(logs), 382)

    def test_timeout_without_return_and_parallel_workers(self):
        self.assertEqual(report([TIMEOUT], 382)["slow_calls"], [])
        result = report([CALL + CALL.replace(b"2642", b"2643")], 382)
        self.assertEqual(len(result["slow_calls"]), 2)
        self.assertEqual(result["timecheck_timeouts"], [])

    def test_wrong_origin_or_method(self):
        for log in (CALL.replace(b"1041", b"1042"), b"noise " + CALL,
                    CALL.replace(b"AudioFlinger:", b"Other:"), TIMEOUT.replace(b"1041", b"0"),
                    TIMEOUT.replace(b"createTrack", b"createRecord"), TIMEOUT.rstrip() + b" extra"):
            with self.subTest(log=log), self.assertRaises(ValueError):
                report([log], 382)
        with self.assertRaises(ValueError):
            report([CALL + TIMEOUT], 383)
        with self.assertRaises(ValueError):
            report([CALL], 0)

    def test_invalid_or_duplicate_measurements(self):
        for log in (CALL + CALL, CALL.replace(b"100000", b"99999"),
                    CALL.replace(b"80000", b"100000"), CALL.replace(b"6000", b"9000"),
                    CALL.replace(b"100/2", b"100/-2"), CALL.rstrip() + b" extra",
                    CALL.replace(b"tail=", b"other=")):
            with self.subTest(log=log), self.assertRaises(ValueError):
                report([TIMEOUT + log], 382)
