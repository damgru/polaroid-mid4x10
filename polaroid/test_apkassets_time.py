import os
from pathlib import Path
import unittest

from check_apkassets_time import slowest


AMS = b"I/boot_progress_ams_ready(  641): 482793\r\n"
HOME = b"I/am_proc_start(  641): [0,1803,10065,com.android.launcher3,bound-service,{}]\r\n"
SYSTEM = (b"W/ApkAssetsTime(  641): first=0 wall_us=3045584 cpu_us=8660 "
          b"enter_us=1023152 callback_us=9 release_us=2022422\r\n")
FIRST = (b"W/ApkAssetsTime( 1803): first=1 wall_us=9022109 cpu_us=1009 "
         b"enter_us=6998538 callback_us=10 release_us=2023561\r\n")
NEXT = (b"W/ApkAssetsTime( 1803): first=0 wall_us=8424692 cpu_us=23344 "
        b"enter_us=125942 callback_us=9 release_us=8298740\r\n")


class TimingTest(unittest.TestCase):
    def test_slowest_per_process(self):
        log = AMS + FIRST + SYSTEM + HOME + NEXT
        self.assertEqual(slowest(log)["Launcher3"].wall_us, 8424692)
        samples = slowest(log + FIRST)
        self.assertEqual(samples["system_server"].wall_us, 3045584)
        self.assertEqual(samples["Launcher3"].enter_us, 6998538)

    def test_reject_ambiguous_or_incomplete_timing(self):
        log = AMS + SYSTEM + HOME + FIRST
        for bad in (log + HOME, AMS + log, log + b"I/am_proc_died( 641): [0,1803,app,0,0]\n",
                    log.replace(b"( 1803)", b"( 1804)"), log.replace(b"6998538", b"100"),
                    log.replace(b"release_us", b"missing"), log.replace(SYSTEM, b"")):
            with self.assertRaises(ValueError):
                slowest(bad)

    @unittest.skipUnless(os.getenv("DW_ASSET_LOG"), "requires private phase timing console")
    def test_arm_phase_sample(self):
        samples = slowest(Path(os.environ["DW_ASSET_LOG"]).read_bytes())
        self.assertEqual(samples["Launcher3"].wall_us, 9022109)
        self.assertEqual(samples["system_server"].wall_us, 3045584)
