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


def console_lines(log):
    # QEMU writes LF directly. Its register record can interrupt logcat
    # immediately before the guest's CRLF. Keep the entire write for duties().
    log = re.sub(rb"^([VDIWEF]/[\w.-]+ *\( *\d+\): [^\r\n]*?)(MID4X10-PWM0 [^\r\n]+)\n\r\n",
                 rb"\1\n\2\n", log, flags=re.M)
    # printk can insert an AVC after the complete message but before its
    # CRLF. Require both line endings and keep the denial as a separate row.
    log = re.sub(rb"^(I/DisplayPowerController *\( *\d+\): Window Manager Policy screenTurningOn complete)"
                 rb"(\[ *\d+\.\d{6}\] type=1400 audit\(\d+\.\d+:\d+\): avc: +denied +[^\r\n]+)"
                 rb"\r\n\r\n", rb"\1\n\2\n", log, flags=re.M)
    return log.replace(b"\r", b"")


def check_handoff(log):
    """Check only the initial LVDS handoff through ActivityManager readiness."""
    log = console_lines(log)
    panel = list(re.finditer(rb"^MID4X10-panel-start$", log, re.M))
    ready = list(re.finditer(rb"^I/boot_progress_ams_ready *\( *(\d+)\): \d+$", log, re.M))
    require(len(panel) == len(ready) == 1, "missing or repeated panel or AMS startup")
    trace = log[panel[0].end():ready[0].start()]
    screen = re.search(rb"^I/DisplayPowerController *\( *(\d+)\): "
                       rb"Window Manager Policy screenTurningOn complete$", trace, re.M)
    require(screen and screen[1] == ready[0][1], "missing screen transition from system_server")
    writes = duties(trace)
    require(duties(trace[:screen.start()]) and set(writes) == {931} and b"ctrl=8" not in trace,
            f"unexpected startup PWM0 sequence {writes}")


def check_sweep(log, *, require_boot=False):
    """Match Android framework readback and the final PWM duty for each request."""
    log = console_lines(log)
    # printk can run between the shell writing a marker and its newline.
    log = re.sub(rb"^(MID4X10-(?:brightness-start|result=0\.\d+))(?=\[ *\d+\.\d+\] )", rb"\1\n", log, flags=re.M)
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
    # BrightnessSynchronizer may round-trip the setting through [1,255]
    # before get-brightness. Match that exact alternative and its own duty.
    levels = (b"0.25", b"0.75", b"0.5")
    require(len(markers) == 8 and markers[0][1] == b"brightness-start" and
            markers[-1][1] == b"brightness-end", "missing Android brightness cycle")
    retries = list(re.finditer(rb"^MID4X10-reapply(.*)$", log, re.M))
    for index, value in enumerate(levels):
        begin, end = markers[1 + index * 2:3 + index * 2]
        rounded = int(254 * float(value) + 0.5) / 254
        synchronized = format(rounded, ".7g").encode()
        require(begin[1] == b"request=" + value and
                end[1] in (b"result=" + value, b"result=" + synchronized),
                "missing or incorrect Android brightness results")
        # Android can report the setting before the asynchronous panel
        # update. Stop at the next request or the end of this sweep.
        boundary = markers[3 + index * 2]
        offset = begin.end()
        if retries and offset < retries[0].start() < end.start():
            retry = retries.pop(0)
            require(index > 0 and retry[1] == b"=" + value, "unexpected brightness retry")
            offset = retry.end()
        writes = duties(log[offset:boundary.start()])
        actual = float(end[1].split(b"=")[1])
        require(writes and writes[-1] == duty_ticks(actual),
                f"missing PWM0 response to {value.decode()}")
    require(not retries, "repeated or misplaced brightness retry")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--handoff", action="store_true", help="check startup brightness through AMS readiness")
    mode.add_argument("--hwc-trace", type=Path, help="separate combined launcher log of the HWC probe")
    args = parser.parse_args()
    normal = args.console.read_bytes()
    if args.handoff:
        check_android_panel(normal, backlight=True)
        check_handoff(normal)
        print("PASS PWM0 held at 931/1856 through AMS readiness")
    elif args.hwc_trace:
        check_hwc(normal, args.hwc_trace.read_bytes())
        print("PASS HWC power cycle without stale PWM0 duty")
    else:
        check_android_panel(normal, backlight=True)
        check_sweep(normal)
        print("PASS Android framework and PWM0 brightness sweep")
