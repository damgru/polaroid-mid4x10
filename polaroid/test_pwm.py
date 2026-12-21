"""Regression cases for the PWM backlight diagnostics."""
import os
from pathlib import Path
import unittest

from check_pwm import check_hwc, check_sweep, duties, duty_ticks


class PwmTest(unittest.TestCase):
    def test_controller_ticks(self):
        self.assertEqual([duty_ticks(v) for v in (0, 0.25, 0.75, 0.5, 1)], [0, 458, 1390, 924, 1856])
        for bad in (b"period=0 duty=0 ctrl=11", b"period=1856 duty=1857 ctrl=11",
                    b"period=1856 duty=458 ctrl=8", b"period=1856 duty=1390 ctrl=1"):
            with self.assertRaises(ValueError):
                duties(b"MID4X10-PWM0 " + bad)

    def test_android_requests(self):
        log = b"MID4X10-brightness-start\n"
        for level, ticks in ((b"0.25", b"458"), (b"0.75", b"1390"), (b"0.5", b"924")):
            log += (b"MID4X10-request=" + level + b"\nMID4X10-PWM0 period=1856 duty=" + ticks +
                    b" ctrl=11\nMID4X10-result=" + level + b"\n")
        log += b"MID4X10-brightness-end\n"
        check_sweep(log.replace(b"\n", b"\r\n"))
        ready = b"MID4X10-power-boot-complete\n"
        check_sweep(ready + log, require_boot=True)
        for invalid in (log, log + ready, ready + ready + log, b"echo " + ready + log,
                        ready + log + b"  mBrightnessReason=override(boot)\n"):
            with self.assertRaises(ValueError):
                check_sweep(invalid, require_boot=True)
        for bad in (log + log, log + b"java.lang.SecurityException", log + b"MID4X10-HWC level=25",
                    log.replace(b"duty=924", b"duty=1390"), log.replace(b"result=0.25", b"result=0.5"),
                    log.replace(b"request=0.75", b"request=0.5"), log.replace(b"PWM0", b"PWM1"),
                    log.replace(b"brightness-end", b"timeout")):
            with self.assertRaises(ValueError):
                check_sweep(bad)

    @unittest.skipUnless(os.getenv("PWM_PROBE"), "requires private HWC and QEMU logs")
    def test_private_probe(self):
        path = Path(os.environ["PWM_PROBE"])
        log = (path / "guest.log").read_bytes()
        trace = (path / "apex.log").read_bytes()
        check_hwc(log, trace)
        for bad in (log.replace(b"level=50", b"level=75"), log.replace(b"ok=1", b"ok=0")):
            with self.assertRaises(ValueError):
                check_hwc(bad, trace)
        with self.assertRaisesRegex(ValueError, "unexpected PWM0 cycle"):
            check_hwc(log, trace.replace(b"duty=924", b"duty=1390 ctrl=11\nMID4X10-PWM0 period=1856 duty=924"))
