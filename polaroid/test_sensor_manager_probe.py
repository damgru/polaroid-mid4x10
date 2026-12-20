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
