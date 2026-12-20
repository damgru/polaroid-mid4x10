"""SensorManager sample, flush, process identity and VM boot gate."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from check_sensor_manager_probe import passed


STAMP = b"01-02 01:02:03.123456  "
BOOT = STAMP + b"1000 98 99 I UserController: Finished processing BOOT_COMPLETED for u0\n"
TRIGGER = STAMP + b"shell 163 163 I VMcheck : starting sensor probe after BOOT_COMPLETED\n"
START = (STAMP + b"1000 98 99 I am_proc_start: [0,182,10075,org.mid4x10.sensorprobe,"
         b"next-top-activity,{org.mid4x10.sensorprobe/org.mid4x10.sensorprobe.Probe}]\n")
MAIN = STAMP + b"10075 182 182 I MidSensorProbe: "
ROWS = [MAIN + msg + b"\n" for msg in (
    b"START pose=5", b"REGISTER STK8312 periodUs=20000", b"SAMPLES xyz=[0.0, 0.0, 9.6936]",
    b"PASS STK8312 pose=5 flush=1 count=8 spanNs=140000000")]
GOOD = BOOT + TRIGGER + START + b"".join(ROWS)


class SensorManagerTest(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(passed(GOOD))
        self.assertTrue(passed(GOOD.replace(b"shell", b"2000").replace(b"next-top-activity", b"activity")
                              .replace(b"/org.mid4x10.sensorprobe.", b"/.")))

    def test_single_run(self):
        for line in (BOOT, TRIGGER, START, *ROWS):
            self.assertFalse(passed(GOOD.replace(line, b"")))
            self.assertFalse(passed(GOOD + line))
        for left, right in ((BOOT, TRIGGER), (TRIGGER, START), (START, ROWS[0]), *zip(ROWS, ROWS[1:])):
            self.assertFalse(passed(GOOD.replace(left + right, right + left)))
        for suffix in (b"am_anr  : [0,182,org.mid4x10.sensorprobe,",
                       b"am_crash: [182,0,org.mid4x10.sensorprobe,", MAIN + b"FAIL timeout\n"):
            self.assertFalse(passed(GOOD + suffix))

    def test_identity_and_pose(self):
        for token, invalid in ((b"shell", b"root"), (b"for u0", b"for u1"), (b".Probe}", b".Wrong}"),
                               (b"pose=5", b"pose=6"), (b"20000", b"10000"), (b"9.6936", b"-9.6936"),
                               (b"9.6936", b"NaN"), (b"0.0", b"0.1"), (b"count=8", b"count=7"),
                               (b"140000000", b"99999999"), (b"flush=1", b"flush=0")):
            self.assertFalse(passed(GOOD.replace(token, invalid)), token)
        for invalid in (b"10076 182 182 I", b"10075 182 183 I", b"10075 183 183 I", b"10075 182 182 E"):
            self.assertFalse(passed(GOOD.replace(b"10075 182 182 I", invalid, 1)))

    def test_ordered_private_logs(self):
        with tempfile.TemporaryDirectory() as temp:
            start, end = Path(temp) / "start", Path(temp) / "end"
            start.write_bytes(b"private-sentinel\n" + BOOT + TRIGGER + START)
            end.write_bytes(b"".join(ROWS))
            script = Path(__file__).with_name("check_sensor_manager_probe.py")
            for files, code in (((start, end), 0), ((end, start), 2)):
                result = subprocess.run([sys.executable, "-B", script, *files], capture_output=True)
                self.assertEqual(result.returncode, code)
                self.assertNotIn(b"private-sentinel", result.stdout + result.stderr)


SYSTEM = STAMP + b"1000 98 102 I "
APP = STAMP + b"10075 182 182 I MidRotationProbe: "
WM = SYSTEM + b"wm_set_requested_orientation: ["
CONFIG = (SYSTEM + b"WindowManager: Override config changes=20000480 {1.0 sw600dp w600dp h1024dp port "
          b"winConfig={ mBounds=Rect(0, 0 - 600, 1024) mDisplayRotation=ROTATION_90 "
          b"mWindowingMode=fullscreen mRotation=ROTATION_90} s.9} for displayId=0\n")
ROTATE_ROWS = [
    BOOT, STAMP + b"shell 161 161 I VMcheck : landscape 1024x600 rotation=0 confirmed\n",
    TRIGGER.replace(b"sensor", b"rotation"),
    SYSTEM + b"wm_create_activity: [0,123,5,org.mid4x10.sensorprobe/.Probe,"
    b"org.mid4x10.sensorprobe.ROTATE,NULL,NULL,268435456]\n",
    START, APP + b"START pose=2\n", WM + b"5,org.mid4x10.sensorprobe/.Probe]\n",
    APP + b"REGISTER STK8312 periodUs=20000\n",
    APP + b"BEFORE rotation=0 size=1024x600 orientation=landscape focus=1 count=8 spanNs=100000000\n",
    APP + b"REQUEST FULL_SENSOR\n", WM + b"10,org.mid4x10.sensorprobe/.Probe]\n", CONFIG,
    APP + b"AFTER rotation=90 size=600x1024 orientation=portrait focus=1 count=12 spanNs=210000000\n",
    APP + b"PASS STK8312 pose=2 rotation=90 config=1\n",
]
ROTATE = b"".join(ROTATE_ROWS)


class RotationTest(unittest.TestCase):
    def test_explicit_mode(self):
        self.assertTrue(passed(ROTATE, rotation=True))
        self.assertTrue(passed(ROTATE.replace(b"shell", b"2000").replace(b"/.Probe", b"/org.mid4x10.sensorprobe.Probe")
                               .replace(b"\n", b"\r\n"), rotation=True))
        self.assertFalse(passed(ROTATE))
        self.assertFalse(passed(GOOD, rotation=True))

    def test_exact_order(self):
        for row in ROTATE_ROWS:
            self.assertFalse(passed(ROTATE.replace(row, b""), rotation=True), row)
            self.assertFalse(passed(ROTATE.replace(row, row * 2), rotation=True), row)
        for left, right in zip(ROTATE_ROWS, ROTATE_ROWS[1:]):
            self.assertFalse(passed(ROTATE.replace(left + right, right + left), rotation=True), left)

    def test_mismatch(self):
        for old, new in ((b"for u0", b"for u1"), (b"shell", b"root"), (b"rotation=0 confirmed", b"unconfirmed"),
                         (b"ROTATE", b"ROTATE2"), (b"0,123", b"1,123"), (b".Probe}", b".Wrong}"),
                         (b"98 99 I am", b"97 99 I am"), (b"98 102 I wm", b"96 102 I wm"),
                         (b"98 102 I Window", b"97 102 I Window"), (b"10075 182", b"10076 182"),
                         (b"182 182 I", b"182 185 I"), (b"182 182 I", b"182 182 E"),
                         (b"pose=2", b"pose=5"), (b"[5,", b"[1,"), (b"[10,", b"[4,"),
                         (b"focus=1", b"focus=0"), (b"count=8", b"count=7"), (b"count=12", b"count=0"),
                         (b"100000000", b"99999999"), (b"210000000", b"99999999"),
                         (b"size=600x1024", b"size=1024x600"), (b"AFTER rotation=90", b"AFTER rotation=270"),
                         (b"20000480", b"20000400"), (b"port ", b"land "), (b"600, 1024", b"1024, 600"),
                         (b"ROTATION_90", b"ROTATION_270"), (b"displayId=0", b"displayId=1"),
                         (b"config=1", b"config=0")):
            self.assertFalse(passed(ROTATE.replace(old, new, 1), rotation=True), old)

    def test_failures_and_unrelated_changes(self):
        for suffix in (APP + b"FAIL timeout\n", ROWS[0], b"am_anr: [0,182,org.mid4x10.sensorprobe,",
                       b"am_crash: [182,0,org.mid4x10.sensorprobe,"):
            self.assertFalse(passed(ROTATE + suffix, rotation=True))
        unrelated = CONFIG.replace(b"displayId=0", b"displayId=1") + WM + b"-1,other/.Launcher]\n"
        self.assertTrue(passed(ROTATE.replace(CONFIG, CONFIG + unrelated), rotation=True))
        reversal = CONFIG.replace(b"ROTATION_90", b"ROTATION_0").replace(b"20000480", b"20")
        self.assertFalse(passed(ROTATE.replace(CONFIG, CONFIG + reversal), rotation=True))

    def test_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            start, end = Path(temp) / "start", Path(temp) / "end"
            start.write_bytes(b"private-sentinel\n" + b"".join(ROTATE_ROWS[:5]))
            end.write_bytes(b"".join(ROTATE_ROWS[5:]))
            script = Path(__file__).with_name("check_sensor_manager_probe.py")
            for files, code in (((start, end), 0), ((end, start), 2)):
                result = subprocess.run([sys.executable, "-B", script, "--rotation", *files], capture_output=True)
                self.assertEqual(result.returncode, code)
                self.assertNotIn(b"private-sentinel", result.stdout + result.stderr)
