#!/usr/bin/env python3
"""Check both halves of a MediaStore Downloads run in a private QEMU log."""
import argparse
from pathlib import Path
import re

from check_stock import require


PICKER = b"com.android.providers.media.module/com.android.providers.media.photopicker.PhotoPickerActivity"
GRANT = "Read-only picker grant  ·  57,600 pixels verified".encode()


def picker_session(lines):
    marks = [line for line in lines if line.startswith(
        (b"MID-picker-", b"MID-grant-", b"MID4X10-picker-", b"MID4X10-download-"))]
    require(len(marks) == 12 and marks[0:2] == [b"MID-grant-start", b"MID4X10-download-publish"]
            and marks[3:9] == [b"MID4X10-download-published", b"MID-picker-launch", b"MID-picker-ready",
                              b"MID-picker-tapped", b"MID4X10-picker-verified", b"MID4X10-download-remove"]
            and marks[10:] == [b"MID4X10-download-deleted", b"MID-picker-end"],
            "incomplete or repeated picker session")
    segment = lines[lines.index(marks[3]):lines.index(marks[8])]
    events = [line for line in segment if line.startswith(
        (b"Success", b"Failure", b"Status:", b"Activity:", b"  mCurrentFocus=", b"MID-picker-",
         b"Read-only picker grant", b"MID4X10-picker-"))]
    require(len(events) == 9 and events[:4] == [b"Success", b"Status: ok", b"Activity: " + PICKER,
                                              b"MID-picker-launch"]
            and re.fullmatch(rb"  mCurrentFocus=Window[{][0-9a-f]+ u0 " + re.escape(PICKER) + rb"[}]", events[4])
            and events[5:] == [b"MID-picker-ready", b"MID-picker-tapped", GRANT, b"MID4X10-picker-verified"],
            "missing picker focus, selection or read-only pixel verification")
    return marks[1:4] + marks[8:11]


def verify(log, *, picker=False):
    lines = log.splitlines()
    markers = [line for line in lines if line.startswith(b"MID4X10-download-")]
    if picker:
        markers = picker_session(lines)
    require(len(markers) == (6 if picker else 8), "expected two complete Downloads observations")
    pids = []
    for index, (action, result) in enumerate(((b"publish", b"published"), (b"remove", b"deleted"))):
        width = 3 if picker else 4
        start, pid, end, *status = markers[index * width:(index + 1) * width]
        require(start == b"MID4X10-download-" + action and end == b"MID4X10-download-" + result
                and status == ([] if picker else [b"MID4X10-download-ok"]), "unexpected Downloads phase")
        match = re.fullmatch(rb"MID4X10-download-pid=([1-9][0-9]*)", pid)
        require(match, "expected app process")
        pids.append(match[1])
        segment = lines[lines.index(start):lines.index(end)]
        evidence = [line for line in segment if line.startswith(
            (b"Success", b"Failure", b"Status:", b"Activity:", b"MID4X10-download-pid=",
             b"published pixels=", b"deleted pixels="))]
        expected = [b"Status: ok", b"Activity: org.mid4x10.downloadprobe/.Probe", pid,
                    result + b" pixels=57600"]
        require(evidence == ([b"Success"] if index == 0 else []) + expected,
                "missing install, foreground activity or PNG verification")
    require(pids[0] != pids[1], "reopen needs a new process")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--picker", action="store_true", help="require the combined cross-app picker session")
    args = parser.parse_args()
    try:
        verify(args.log.read_bytes(), picker=args.picker)
    except ValueError as exc:
        parser.error(str(exc))
    if args.picker:
        print("PASS system picker and read-only grant for 57600 pixels")
    print("PASS MediaStore Downloads published, reopened in another process and deleted")
