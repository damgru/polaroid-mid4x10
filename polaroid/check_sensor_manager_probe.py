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


def passed(log):
    activity = activity_start(log, PACKAGE)
    if not activity:
        return False
    pid, uid, start = activity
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
    args = parser.parse_args()
    try:
        ok = passed(b"\n".join(read_local(p, 8 << 20) for p in args.logcat))
    except (OSError, ValueError):
        parser.error("Expected nonempty regular logcat files up to 8 MiB each")
    print("PASS STK8312 pose=5 flush=1" if ok else "Incomplete or failed SensorManager test")
    raise SystemExit(0 if ok else 2)
