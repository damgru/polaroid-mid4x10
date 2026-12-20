#!/usr/bin/env python3
"""Check one QEMU STK8312 run from ordered Android 17 uid/threadtime logs."""
import argparse
from pathlib import Path
import re

from check_codec_probe import activity_start
from check_stock import read_local
from check_webview_probe import STAMP


PACKAGE = rb"org\.mid4x10\.sensorprobe"
BOOT = rb"1000 +\d+ +\d+ I UserController *: Finished processing BOOT_COMPLETED for u0"
TRIGGER = rb"(?:shell|2000) +\d+ +\d+ I VMcheck *: starting sensor probe after BOOT_COMPLETED"


def window_samples(message, prefix):
    stats = re.fullmatch(prefix + rb" focus=1 count=([1-9]\d{0,8}) spanNs=([1-9]\d{0,17})", message)
    return bool(stats and int(stats[1]) >= 8 and int(stats[2]) >= 100000000)


def rotation_passed(log, pid, uid, start):
    """Correlate one ROTATE launch with the display transition and focused sample windows."""
    system = STAMP + rb"1000 +([1-9]\d*) +[1-9]\d* I "
    shell = STAMP + rb"(?:shell|2000) +[1-9]\d* +[1-9]\d* I VMcheck *: "
    component = PACKAGE + rb"/(?:" + PACKAGE + rb")?\.Probe"
    boots = list(re.finditer(system + rb"UserController *: Finished processing BOOT_COMPLETED for u0\r?$",
                             log, re.M))
    checks = list(re.finditer(shell + rb"landscape 1024x600 rotation=0 confirmed\r?$", log, re.M))
    triggers = list(re.finditer(shell + rb"starting rotation probe after BOOT_COMPLETED\r?$", log, re.M))
    creates = list(re.finditer(system + rb"wm_create_activity *: \[(\d+),\d+,\d+,(" + PACKAGE
                               + rb"/[^\r\n]*)", log, re.M))
    starts = list(re.finditer(system + rb"am_proc_start *: \[\d+,\d+,\d+," + PACKAGE + rb",[^\r\n]*",
                              log, re.M))
    if any(len(rows) != 1 for rows in (boots, checks, triggers, creates, starts)):
        return False
    boot, check, trigger, create, proc = boots[0], checks[0], triggers[0], creates[0], starts[0]
    if not boot.end() < check.start() < trigger.start() < create.start() < proc.start():
        return False
    if not boot[1] == create[1] == proc[1] or pid == proc[1] or create[2] != b"0":
        return False
    if not re.fullmatch(component + rb"," + PACKAGE + rb"\.ROTATE,NULL,NULL,\d+\]", create[3]):
        return False
    markers = list(re.finditer(STAMP + rb"(\S+) +(\d+) +(\d+) (\w) (Mid(?:Rotation|Sensor)Probe) *: ([^\r\n]*)",
                               log, re.M))
    if len(markers) != 6 or markers[0].start() <= start:
        return False
    if any(m.groups()[:5] != (uid, pid, pid, b"I", b"MidRotationProbe") for m in markers):
        return False
    launch, registration, before, request, after, result = markers
    if launch[6] != b"START pose=2" or registration[6] != b"REGISTER STK8312 periodUs=20000":
        return False
    if request[6] != b"REQUEST FULL_SENSOR" or result[6] != b"PASS STK8312 pose=2 rotation=90 config=1":
        return False
    if not window_samples(before[6], rb"BEFORE rotation=0 size=1024x600 orientation=landscape"):
        return False
    if not window_samples(after[6], rb"AFTER rotation=90 size=600x1024 orientation=portrait"):
        return False

    # ActivityClientController records NOSENSOR (5) and FULL_SENSOR (10) before policy runs.
    requests = list(re.finditer(system + rb"wm_set_requested_orientation *: \[(-?\d+),"
                                + component + rb"\]\r?$", log, re.M))
    if [m.groups() for m in requests] != [(boot[1], b"5"), (boot[1], b"10")]:
        return False
    if not launch.end() < requests[0].start() < registration.start():
        return False
    if not request.end() < requests[1].start() < after.start():
        return False

    # DisplayContent logs a hexadecimal Configuration delta. Require CONFIG_ORIENTATION
    # (0x80) on display 0 and no reversal before the app reports success.
    changes = re.finditer(system + rb"WindowManager *: Override config changes=([0-9a-f]{1,8}) "
                          rb"([^\r\n]*) for displayId=0\r?$", log[requests[1].end():result.start()], re.M)
    rotated = False
    for change in changes:
        if change[1] != boot[1]:
            return False
        if int(change[2], 16) & 0x80:
            if rotated or requests[1].end() + change.start() >= after.start():
                return False
            rotated = True
        if rotated and not all(s in change[3] for s in (
                b" port ", b" mBounds=Rect(0, 0 - 600, 1024)", b" mDisplayRotation=ROTATION_90 ",
                b" mWindowingMode=fullscreen ", b" mRotation=ROTATION_90}")):
            return False
    return rotated


def passed(log, *, rotation=False):
    activity = activity_start(log, PACKAGE)
    if not activity:
        return False
    pid, uid, start = activity
    if rotation:
        return rotation_passed(log, pid, uid, start)
    boots = list(re.finditer(STAMP + BOOT + rb"\r?$", log, re.M))
    triggers = list(re.finditer(STAMP + TRIGGER + rb"\r?$", log, re.M))
    if len(boots) != 1 or len(triggers) != 1 or not boots[0].end() < triggers[0].start() < start:
        return False
    markers = list(re.finditer(STAMP + rb"(\S+) +(\d+) +(\d+) (\w) MidSensorProbe *: ([^\r\n]*)",
                               log, re.M))
    if len(markers) != 4 or markers[0].start() <= start:
        return False
    if any(m.groups()[:4] != (uid, pid, pid, b"I") for m in markers):
        return False
    launch, registration, sample, result = (m[5] for m in markers)
    if launch != b"START pose=5" or registration != b"REGISTER STK8312 periodUs=20000":
        return False
    vector = re.fullmatch(rb"SAMPLES xyz=\[(-?\d\.\d{1,8}), (-?\d\.\d{1,8}), (-?\d\.\d{1,8})\]", sample)
    if not vector or not all(abs(float(v) - expected) < .0002
                             for v, expected in zip(vector.groups(), (0, 0, 9.6936))):
        return False
    match = re.fullmatch(rb"PASS STK8312 pose=5 flush=1 count=([1-9]\d{0,8}) spanNs=([1-9]\d{0,17})", result)
    return bool(match and int(match[1]) >= 8 and int(match[2]) >= 100000000)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logcat", nargs="+", type=Path)
    parser.add_argument("--rotation", action="store_true", help="require the pose 2 FULL_SENSOR run")
    args = parser.parse_args()
    try:
        ok = passed(b"\n".join(read_local(p, 8 << 20) for p in args.logcat), rotation=args.rotation)
    except (OSError, ValueError):
        parser.error("Expected nonempty regular logcat files up to 8 MiB each")
    success = "PASS STK8312 pose=2 rotation=90 config=1" if args.rotation else "PASS STK8312 pose=5 flush=1"
    print(success if ok else "Incomplete or failed SensorManager test")
    raise SystemExit(0 if ok else 2)
