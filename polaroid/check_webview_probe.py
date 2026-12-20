#!/usr/bin/env python3
"""Check one QEMU WebView run from private uid/threadtime logcat files, oldest first."""
import argparse
from pathlib import Path
import re

from check_stock import read_local


STAMP = rb"^\d\d-\d\d \d\d:\d\d:\d\d\.\d+ +"
PACKAGE = rb"org\.mid4x10\.webprobe"
EXPECTED = [b"START", b"PROVIDER com.android.webview", b"DOM_OK", b"PASS DOM_PIXELCOPY"]


def passed(log):
    starts = list(re.finditer(STAMP + rb"1000 +\d+ +\d+ I am_proc_start: "
                              rb"\[0,([1-9]\d*),(1\d{4})," + PACKAGE + rb",([^\r\n]*)", log, re.M))
    if len(starts) != 1:
        return False
    pid, uid, component = starts[0].groups()
    # HostingRecord.isTypeActivity also covers asynchronous starts in TaskFragment.
    if not re.fullmatch(rb"(?:next-)?(?:top-)?activity,\{" + PACKAGE + rb"/(?:" + PACKAGE + rb")?\.Probe\}\]", component):
        return False
    tail = log[starts[0].end():]
    markers = re.findall(STAMP + uid + rb" +" + pid + rb" +" + pid
                         + rb" I MidWebProbe *: ([^\r\n]*)", tail, re.M)
    return markers == EXPECTED and not re.search(
        rb"am_(?:crash|anr) *: \[(?:" + pid + rb",0|0," + pid + rb")," + PACKAGE + rb",", tail)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logcat", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        ok = passed(b"\n".join(read_local(p, 8 << 20) for p in args.logcat))
    except (OSError, ValueError):
        parser.error("Expected nonempty regular logcat files up to 8 MiB each")
    print("PASS DOM_PIXELCOPY" if ok else "Incomplete or failed WebView test")
    raise SystemExit(0 if ok else 2)
