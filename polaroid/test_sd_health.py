"""Synthetic console tests for the QEMU AXP192 scenario-zero milestone."""
import os
from pathlib import Path
import unittest

from check_sd_health import verify_sd_health


LOG = b"""[    2.135000] init: Loaded kernel module /lib/modules/mid4x10_power_test.ko
[   51.446000] init: ... started service 'vendor.health-default' has pid 123
[   52.100000] servicemanager: Caller(pid=123,uid=1000,sid=u:r:hal_health_default:s0) Found android.hardware.health.IHealth/default in device VINTF manifest.
[   52.170000] healthd: battery l=97 v=4127 t=0.0 h=1 st=2 c=434000 chg=au
[   98.401333] servicemanager: Caller(pid=456,uid=1000,sid=u:r:system_server:s0) Found android.hardware.health.IHealth/default in device VINTF manifest.
[   98.406111] healthd: battery l=97 v=4127 t=0.0 h=1 st=2 c=434000 chg=au
[  110.010000] servicemanager: Caller(pid=456,uid=1000,sid=u:r:system_server:s0) Found android.hardware.health.IHealth/default in device VINTF manifest.
I/boot_progress_ams_ready(  456): 111000
echo MID4X10-battery-start; dumpsys battery && echo MID4X10-battery-end
MID4X10-battery-start
Current Battery Service state:
  AC powered: true
  USB powered: true
  Wireless powered: false
  Dock powered: false
  Max charging current: 0
  Max charging voltage: 0
  Charge counter: 0
  status: 2
  health: 1
  present: true
  level: 97
  scale: 100
  voltage: 4127
 Time when the latest updated value of the voltage was sent via battery changed broadcast: +5s
  temperature: 0
  technology: Li-ion
  Charging state: 0
  Charging policy: 1
  Capacity level: -1
MID4X10-battery-end
"""


class SdHealthTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("SD_HEALTH_LOG"), "requires a private QEMU Health console")
    def test_framework_report(self):
        verify_sd_health(Path(os.environ["SD_HEALTH_LOG"]).read_bytes())

    def test_serial(self):
        for newline in (b"\n", b"\r\n", b"\r\r\n"):
            verify_sd_health(LOG.replace(b"\n", newline))

    def test_wrong_identity_or_lifecycle(self):
        for key in (b"mid4x10_power_test.ko", b"pid 123", b"pid=123", b"pid=456", b"uid=1000",
                    b"system_server", b"IHealth/default", b"boot_progress_ams_ready", b"456):"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_sd_health(LOG.replace(key, b"wrong"))
        for old, new in ((b"pid=456", b"pid=457"), (b"uid=1000", b"uid=1001"),
                         (b"pid=456,uid=1000", b"pid=456,uid=2000")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                verify_sd_health(LOG.replace(old, new, 1))
        with self.assertRaises(ValueError):
            verify_sd_health(LOG + b"[  120.100000] init: Service 'vendor.health-default' (pid 123) exited\n")

    def test_wrong_battery_reading(self):
        for old, new in ((b"l=97 v=4127", b"none"), (b"c=434000", b"c=0"), (b"chg=au", b"chg=a"),
                         (b"AC powered: true", b"AC powered: false"), (b"status: 2", b"status: 3"),
                         (b"present: true", b"present: false"), (b"level: 97", b"level: 970"),
                         (b"voltage: 4127", b"voltage: 4127200"), (b"Li-ion", b"Unknown"),
                         (b"  scale: 100", b"  level: 16\n  scale: 100"),
                         (b"  health: 1", b"  (UPDATES STOPPED -- use 'reset' to restart)\n  health: 1")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                verify_sd_health(LOG.replace(old, new, 1))

    def test_incomplete_or_reordered(self):
        lines = LOG.splitlines(keepends=True)
        for i in (0, 1, 2, 3, 7, 9, 10, -1):
            with self.subTest(line=i), self.assertRaises(ValueError):
                verify_sd_health(LOG.replace(lines[i], b"", 1))
        for bad in (LOG[:-1], LOG + b"MID4X10-battery-error\n", LOG + lines[-1], lines[9] + LOG, LOG + LOG,
                    lines[7] + LOG.replace(lines[7], b""), LOG.replace(lines[9], b"") + lines[9]):
            with self.assertRaises(ValueError):
                verify_sd_health(bad)
