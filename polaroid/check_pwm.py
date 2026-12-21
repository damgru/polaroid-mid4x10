"""Audit PWM0 control writes from a private RK3126 QEMU test."""
import argparse
from pathlib import Path
import re

from check_stock import require
from sd_panel import check_android_panel


def duty_ticks(level):
    # drm_hwcomposer truncates the linear level, then pwm_bl truncates
    # nanoseconds and pwm-rockchip converts them to PCLK ticks.
    return (25000 * int(255 * level) // 255) * 74250000 // 10**9


def duties(trace):
    lines = [line for line in trace.splitlines() if b"MID4X10-PWM0" in line]
    result = []
    for line in lines:
        match = re.fullmatch(rb"MID4X10-PWM0 period=1856 duty=(\d+) ctrl=(8|11)", line)
        require(match and int(match[1]) <= 1856, "unexpected PWM0 register values")
        require(match[2] == b"11" or int(match[1]) == 0, "disabled PWM0 with nonzero duty")
        if match[2] == b"11":
            result.append(int(match[1]))
    return result


def check_hwc(log, trace):
    """The diagnostic HWC calls SetBrightness during backlight discovery."""
    check_android_panel(log, backlight=True)
    pid = re.search(rb"started service 'vendor\.hwcomposer-3' has pid (\d+)", log)[1]
    events = re.findall(rb"^I/drmhwc *\( *(\d+)\): MID4X10-HWC level=(-?\d+) ok=(\d+)$",
                        log.replace(b"\r", b""), re.M)
    require(events == [(pid, level, b"1") for level in (b"25", b"75", b"-100", b"50")],
            "missing composer brightness cycle")
    # Earlier rejected boot paths may also have initialized PWM. Isolate
    # the final guest after the last checked register handoff.
    marker = b"PASS bootrk registers after OP-TEE and Linux inputs after decompression"
    require(marker in trace, "missing final guest handoff")
    observed = duties(trace.rsplit(marker, 1)[1])
    require(observed == [0, duty_ticks(0.25), duty_ticks(0.75), 0, duty_ticks(0.5)],
            f"unexpected PWM0 cycle {observed}")


def check_sweep(log, *, require_boot=False):
    """Match Android framework readback and the final PWM duty for each request."""
    log = log.replace(b"\r", b"")
    require(b"*** WATCHDOG KILLING SYSTEM PROCESS:" not in log and
            b"FATAL EXCEPTION IN SYSTEM PROCESS" not in log and
            b"init: Service 'zygote' (pid " not in log, "Android framework stopped")
    require(b"SecurityException" not in log and b"MID4X10-HWC level=" not in log,
            "permission failure or instrumented composer")
    require(b"mBrightnessReason=override(boot)" not in log, "boot brightness override still active")
    if require_boot:
        ready = list(re.finditer(rb"^MID4X10-power-boot-complete$", log, re.M))
        start = re.search(rb"^MID4X10-brightness-start$", log, re.M)
        require(len(ready) == 1 and start and ready[0].end() < start.start(),
                "missing power service boot completion before brightness requests")
    markers = list(re.finditer(rb"^MID4X10-(brightness-start|request=.*|result=.*|brightness-end)$", log, re.M))
    levels = (b"0.25", b"0.75", b"0.5")
    expected = [b"brightness-start"]
    for value in levels:
        expected.extend([b"request=" + value, b"result=" + value])
    expected.append(b"brightness-end")
    require([m[1] for m in markers] == expected, "missing or incorrect Android brightness results")
    for index, value in enumerate(levels):
        begin, end = markers[1 + index * 2:3 + index * 2]
        writes = duties(log[begin.end():end.start()])
        require(writes and writes[-1] == duty_ticks(float(value)),
                f"missing PWM0 response to {value.decode()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("--hwc-trace", type=Path, help="separate combined launcher log of the HWC probe")
    args = parser.parse_args()
    normal = args.console.read_bytes()
    if args.hwc_trace:
        check_hwc(normal, args.hwc_trace.read_bytes())
        print("PASS HWC power cycle without stale PWM0 duty")
    else:
        check_android_panel(normal, backlight=True)
        check_sweep(normal)
        print("PASS Android framework and PWM0 brightness sweep")
