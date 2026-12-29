"""Regression cases for the PWM backlight diagnostics."""
import os
from pathlib import Path
import re
import subprocess
import unittest
from xml.etree import ElementTree

from check_pwm import check_handoff, check_hwc, check_sweep, console_lines, duties, duty_ticks


class PwmTest(unittest.TestCase):
    def test_boot_level(self):
        root = Path(__file__).parent
        overlay = root / "android/mid4x10/overlay/frameworks/base/core/res/res/values/config.xml"
        key = "config_screenBrightnessSettingDefault"
        level = int(ElementTree.parse(overlay).findtext(f"integer[@name='{key}']"))
        panel = (root / "kernel/rk3126-midb147pce51-display.dts").read_text()
        default, = re.findall(r"default-brightness-level = <(\d+)>;", panel)
        # BrightnessSynchronizer maps nonzero settings to the full 0..1
        # interval. The linear sysfs controller truncates the result.
        linear = (level - 1) / 254
        self.assertEqual(int(255 * linear), int(default))
        self.assertEqual(duty_ticks(linear), 931)
        self.assertEqual(duty_ticks((102 - 1) / 254), 735)

    @unittest.skipUnless(os.getenv("PWM_FRAMEWORK_APK"), "requires built framework-res.apk and aapt2")
    def test_packaged_boot_level(self):
        dump = subprocess.check_output([os.getenv("AAPT2", "aapt2"), "dump", "resources",
                                        os.environ["PWM_FRAMEWORK_APK"]], text=True)
        for suffix, value in (("Default", 129), ("Minimum", 10), ("Maximum", 255)):
            for kind, name, number in (("integer", suffix, value), ("dimen", suffix + "Float", -2)):
                resource = f"{kind}/config_screenBrightnessSetting{name}"
                values = re.findall(rf"(?m)^ *resource 0x[0-9a-f]+ {resource}\n +\(\) (.+)$", dump)
                self.assertEqual(values, [str(number)], resource)

    def test_controller_ticks(self):
        self.assertEqual([duty_ticks(v) for v in (0, 0.25, 0.75, 0.5, 1)], [0, 458, 1390, 924, 1856])
        for bad in (b"period=0 duty=0 ctrl=11", b"period=1856 duty=1857 ctrl=11",
                    b"period=1856 duty=458 ctrl=8", b"period=1856 duty=1390 ctrl=1"):
            with self.assertRaises(ValueError):
                duties(b"MID4X10-PWM0 " + bad)

    def test_handoff(self):
        start = b"MID4X10-panel-start\n"
        write = b"MID4X10-PWM0 period=1856 duty=931 ctrl=11\n"
        screen = b"I/DisplayPowerController(  618): Window Manager Policy screenTurningOn complete\n"
        ready = b"I/boot_progress_ams_ready(  618): 327076\n"
        old = write.replace(b"931", b"735")
        log = start + write + screen + ready
        check_handoff(log.replace(b"\n", b"\r\n") + old)
        audit = b"[ 1106.032405] type=1400 audit(1000.850:34): avc:  denied  { read } for  tclass=file"
        joined = log.replace(screen, screen[:-1] + audit + b"\r\n\r\n")
        self.assertEqual(console_lines(joined), start + write + screen + audit + b"\n" + ready)
        check_handoff(joined)
        for bad in (joined.replace(b"\r\n\r\n", b"\r\n"), joined.replace(b"complete", b"incomplete"),
                    joined.replace(b" 618", b" 777", 1), joined.replace(b"type=1400", b"other"),
                    joined.replace(write, old), log + log, start + screen + write + ready, log.replace(b" 618", b" 777", 1),
                    log.replace(ready, old + write + ready), log.replace(write, b""),
                    log.replace(ready, b"MID4X10-PWM0 period=1856 duty=0 ctrl=8\n" + ready)):
            with self.assertRaises(ValueError):
                check_handoff(bad)

    @unittest.skipUnless(os.getenv("PWM_HANDOFF_LOG"), "requires LVDS startup trace")
    def test_private_handoff(self):
        check_handoff(Path(os.environ["PWM_HANDOFF_LOG"]).read_bytes())

    def test_async_pwm_response(self):
        start = b"MID4X10-power-boot-complete\nMID4X10-brightness-start\n"
        end = b"MID4X10-brightness-end\n"

        def write(ticks):
            return b"MID4X10-PWM0 period=1856 duty=%d ctrl=11\n" % ticks

        def step(value):
            return b"MID4X10-request=" + value + b"\nMID4X10-result=" + value + b"\n"

        first = start + step(b"0.25")
        rest = step(b"0.75") + write(1390) + step(b"0.5")
        valid = first + write(458) + rest + write(924)
        check_sweep(valid + end + write(87), require_boot=True)
        for bad in (valid + write(87) + end,
                    first + write(458) + rest + end + write(924),
                    first + step(b"0.75") + write(458) + write(1390) +
                    step(b"0.5") + write(924) + end):
            with self.assertRaisesRegex(ValueError, "missing PWM0 response"):
                check_sweep(bad, require_boot=True)

    @unittest.skipUnless(os.getenv("DW_PWM_RETRY"), "requires a private LVDS brightness trace")
    def test_single_retry_after_stale_level(self):
        raw = Path(os.environ["DW_PWM_RETRY"]).read_bytes()
        end = b"\nMID4X10-brightness-end\r\n"
        before, _ = raw.split(end)
        sample = before + end
        check_sweep(sample, require_boot=True)
        self.assertEqual(re.findall(rb"^MID4X10-reapply=([^\r\n]+)", sample, re.M), [b"0.5"])
        retry = b"\nMID4X10-reapply=0.5\r\n"
        first, last = sample.split(retry)
        with self.assertRaisesRegex(ValueError, "missing PWM0 response"):
            check_sweep(first + retry + last.replace(b"duty=924 ", b"duty=1390 "), require_boot=True)

    def test_android_requests(self):
        log = b"MID4X10-brightness-start\n"
        for level, ticks in ((b"0.25", b"458"), (b"0.75", b"1390"), (b"0.5", b"924")):
            log += (b"MID4X10-request=" + level + b"\nMID4X10-PWM0 period=1856 duty=" + ticks +
                    b" ctrl=11\nMID4X10-result=" + level + b"\n")
        log += b"MID4X10-brightness-end\n"
        check_sweep(log.replace(b"\n", b"\r\n"))
        ready = b"MID4X10-power-boot-complete\n"
        check_sweep(ready + log, require_boot=True)
        last = b"MID4X10-request=0.5\n"
        retry = b"MID4X10-reapply=0.5\n"
        check_sweep(log.replace(last, last + retry))
        for bad in (retry + log, log + retry, log.replace(last, last + retry * 2),
                    log.replace(last, last + retry.replace(b"0.5", b"0.75")),
                    log.replace(b"MID4X10-result=0.5", retry + b"MID4X10-result=0.5"),
                    log.replace(b"request=0.25\n", b"request=0.25\nMID4X10-reapply=0.25\n")):
            with self.assertRaises(ValueError):
                check_sweep(bad)
        merged = log.replace(b"MID4X10-PWM0 period=1856 duty=458 ctrl=11\n",
                             b"W/PackageManager(  598): Skipping app data"
                             b"MID4X10-PWM0 period=1856 duty=458 ctrl=11\n\r\n")
        check_sweep(merged)
        for bad in (merged.replace(b"\n\r\n", b"\r\n"), merged.replace(b"duty=458", b"duty=459"),
                    merged.replace(b"ctrl=11", b"ctrl=12", 1),
                    merged.replace(b"W/PackageManager(  598): ", b"echo ")):
            with self.assertRaises(ValueError):
                check_sweep(bad)
        synced = log.replace(b"result=0.25", b"result=0.2519685").replace(b"duty=458", b"duty=465")
        synced = synced.replace(b"result=0.75", b"result=0.7519685")
        check_sweep(ready + synced.replace(b"start", b"start[  513.328054] binder: release"), require_boot=True)
        interrupted = synced.replace(b"result=0.7519685", b"result=0.7519685[  589.348382] read descriptors")
        check_sweep(ready + interrupted, require_boot=True)
        for invalid in (ready + interrupted.replace(b"0.7519685", b"0.7519686"),
                        ready + synced.replace(b"duty=465", b"duty=458"),
                        ready + synced.replace(b"0.2519685", b"0.2519686"),
                        ready + synced.replace(b"start", b"start corrupted"),
                        log, log + ready, ready + ready + log, b"echo " + ready + log,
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
