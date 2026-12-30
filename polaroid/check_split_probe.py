#!/usr/bin/env python3
"""Verify one split APK session in a private Android 17 QEMU serial log."""
import argparse
from pathlib import Path
import re

from check_stock import require


def verify_split(log):
    lines = log.replace(b"\r", b"").splitlines()
    markers = [line for line in lines if line.startswith(b"MID4X10-split-")]
    expected = [b"MID4X10-split-" + name for name in
                b"start clean installed matched loaded focused pass".split()]
    require(markers in (expected, expected + [b"MID4X10-split-end"]), "expected one complete split probe in order")
    start, clean, installed, matched, loaded, focused, passed = map(lines.index, expected)
    session = lines[start:passed]
    require(not any(line.startswith((b"Failure", b"Error:", b"Exception occurred"))
                    for line in session), "guest command failed")
    writes = [line for line in lines[clean:installed] if line.startswith(b"Success")]
    require(len(writes) == 3 and writes[-1] == b"Success"
            and all(re.fullmatch(rb"Success: streamed [1-9][0-9]* bytes", line) for line in writes[:2]),
            "expected two writes followed by commit")
    launch = [line for line in lines[matched:loaded] if line.startswith((b"Status:", b"Activity:", b"API "))]
    require(launch == [b"Status: ok", b"Activity: org.mid4x10.splitprobe/.Probe",
                       b"API 37 config.armeabi_v7a JNI 32"], "missing split activity or JNI result")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    try:
        verify_split(args.log.read_bytes())
    except ValueError as error:
        parser.error(str(error))
    print("PASS QEMU split APK install, byte comparison, ARMv7 JNI and foreground check")
