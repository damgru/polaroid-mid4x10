import os
from pathlib import Path
import unittest

from check_apkassets_time import before_launcher_timeout, slowest


AMS = b"I/boot_progress_ams_ready(  641): 482793\r\n"
HOME = b"I/am_proc_start(  641): [0,1803,10065,com.android.launcher3,bound-service,{}]\r\n"
SYSTEM = (b"W/ApkAssetsTime(  641): first=0 wall_us=3045584 cpu_us=8660 "
          b"enter_us=1023152 callback_us=9 release_us=2022422\r\n")
FIRST = (b"W/ApkAssetsTime( 1803): first=1 wall_us=9022109 cpu_us=1009 "
         b"enter_us=6998538 callback_us=10 release_us=2023561\r\n")
NEXT = (b"W/ApkAssetsTime( 1803): first=0 wall_us=8424692 cpu_us=23344 "
        b"enter_us=125942 callback_us=9 release_us=8298740\r\n")


class TimingTest(unittest.TestCase):
    def test_before_launcher_timeout(self):
        fatal = (b"E/AndroidRuntime( 1803): FATAL EXCEPTION: FinalizerWatchdogDaemon\r\n"
                 b"E/AndroidRuntime( 1803): Process: com.android.launcher3, PID: 1803\r\n"
                 b"E/AndroidRuntime( 1803): java.util.concurrent.TimeoutException: "
                 b"android.content.res.ApkAssets.finalize() timed out after 10 seconds\r\n"
                 b"E/AndroidRuntime( 1803): \tat android.content.res.ApkAssets.nativeDestroy(Native Method)\r\n")
        death = b"I/am_proc_died( 641): [0,1803,com.android.launcher3,0,0]\n"
        prefix = AMS + SYSTEM + HOME + NEXT
        log = prefix + fatal + FIRST + death + HOME
        with self.assertRaises(ValueError):
            slowest(log)
        self.assertEqual(before_launcher_timeout(log), prefix)
        self.assertEqual(slowest(before_launcher_timeout(log))["Launcher3"].wall_us, 8424692)
        for bad in (death + fatal, HOME + fatal, fatal.replace(b"1803", b"1810"),
                    fatal.replace(b"PID: 1803", b"PID: 12"), fatal.replace(b"nativeDestroy", b"close"),
                    fatal.replace(b"launcher3", b"systemui"), fatal.replace(b"ApkAssets", b"AssetManager"),
                    b"E/AndroidRuntime( 1803): FATAL EXCEPTION: main\n" + fatal, b""):
            with self.assertRaises(ValueError):
                before_launcher_timeout(prefix + bad)

    def test_slowest_per_process(self):
        log = AMS + FIRST + SYSTEM + HOME + NEXT
        self.assertEqual(slowest(log)["Launcher3"].wall_us, 8424692)
        samples = slowest(log + FIRST)
        self.assertEqual(samples["system_server"].wall_us, 3045584)
        self.assertEqual(samples["Launcher3"].enter_us, 6998538)

    def test_scheduler_margin_and_legacy_samples(self):
        def measured(queue, margin):
            suffix = f" runqueue_us={queue} margin_us={margin}\r\n".encode()
            return AMS + SYSTEM + HOME + NEXT + FIRST.rstrip() + suffix

        original = slowest(AMS + SYSTEM + HOME + FIRST)
        self.assertEqual(slowest(measured(9010000, 5000)), original)
        result = slowest(measured(9010000, 5000), scheduler=True)
        self.assertIsNone(result["system_server"].min_wait_us)
        self.assertEqual(result["Launcher3"].min_wait_us, 9005000)
        self.assertEqual(result["Launcher3"].cleanup, original["Launcher3"])
        for queue, margin, expected in ((-1, 0, None), (120, 400, 0), (0, 0, 0), (9021102, 0, 9021102)):
            sample = slowest(measured(queue, margin), scheduler=True)["Launcher3"]
            self.assertEqual(sample.min_wait_us, expected)
        for bad in (measured(-2, 0), measured(1, -1), measured(9021103, 0),
                    measured(1, 0).replace(b" margin_us=0", b""), measured(9022110, 0)):
            with self.assertRaises(ValueError):
                slowest(bad)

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
