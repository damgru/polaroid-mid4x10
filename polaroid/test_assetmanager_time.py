import os
from pathlib import Path
import unittest

from check_assetmanager_time import Timing, slowest


START = b"I/boot_progress_system_run(  553): 245763\r\n"
LEGACY = b"W/AssetManagerTime(  553): first=0 wall_us=6365004 cpu_us=409\r\n"
SAMPLE = LEGACY.rstrip() + b" runqueue_us=6000000 margin_us=200\r\n"


class AssetManagerTimeTest(unittest.TestCase):
    def test_slowest_matching_sample(self):
        larger = SAMPLE.replace(b"6365004", b"8365004")
        short = LEGACY.replace(b"6365004", b"250000")
        log = larger + START + larger.replace(b"553", b"5530") + short + SAMPLE
        self.assertEqual(slowest(log), Timing(6365004, 409, 6000000, 200))
        self.assertEqual(slowest(log).min_wait_us, 5999800)
        self.assertEqual(slowest(START + short).wall_us, 250000)

    def test_absence_and_uncertainty(self):
        self.assertIsNone(slowest(START + LEGACY).min_wait_us)
        self.assertIsNone(slowest(START + SAMPLE.replace(b"6000000", b"-1")).min_wait_us)
        self.assertEqual(slowest(START + SAMPLE.replace(b"6000000", b"150")).min_wait_us, 0)
        self.assertEqual(slowest(START + SAMPLE.replace(b"6000000", b"6364795")).min_wait_us,
                         6365004 - 409)

    def test_small_clock_skew(self):
        tiny = LEGACY.replace(b"first=0 wall_us=6365004", b"first=1 wall_us=407")
        self.assertEqual(slowest(START + tiny + SAMPLE).min_wait_us, 5999800)
        with self.assertRaises(ValueError):
            slowest(START + tiny.replace(b"407", b"406") + SAMPLE)

    def test_launcher_identity_and_restart(self):
        ready = b"I/boot_progress_ams_ready(  553): 398905\r\n"
        home = b"I/am_proc_start( 553): [0,1228,10066,com.android.launcher3,bound-service,{}]\r\n"
        sample = SAMPLE.replace(b"  553", b" 1228")
        log = START + ready + home + sample
        self.assertEqual(slowest(log, launcher=True).min_wait_us, 5999800)
        for bad in (START + ready + sample + home, START + ready + home + SAMPLE,
                    ready + START + home + sample, log + home, log.replace(b"(  553)", b"(  554)", 1),
                    log + b"I/am_proc_died( 553): [0,1228,app,0,0]\n"):
            with self.assertRaises(ValueError):
                slowest(bad, launcher=True)

    def test_missing_or_ambiguous_source(self):
        for log in (SAMPLE, START + START + SAMPLE, SAMPLE + START,
                    START + SAMPLE.replace(b"553", b"554"),
                    START + LEGACY.replace(b"6365004", b"249999")):
            with self.subTest(log=log), self.assertRaises(ValueError):
                slowest(log)

    def test_incomplete_or_impossible_records(self):
        for old, new in ((b"6000000", b"6364798"), (b"6000000", b"-2"),
                         (b"409", b"6365007"), (b" margin_us=200", b""),
                         (b" runqueue_us=6000000", b""), (b"200", b"-1"),
                         (b"200", b"200 extra"), (b"first=0", b"first=2")):
            with self.subTest(new=new), self.assertRaises(ValueError):
                slowest(START + SAMPLE + SAMPLE.replace(old, new))

    @unittest.skipUnless(os.getenv("DW_ASSETMANAGER_LOG"), "requires private system_server timings")
    def test_guest(self):
        sample = slowest(Path(os.environ["DW_ASSETMANAGER_LOG"]).read_bytes())
        self.assertGreaterEqual(sample.wall_us, 250000)
