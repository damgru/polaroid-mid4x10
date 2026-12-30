"""Compare MediaProvider project IDs in control and patched ARMv7 guest logs."""
import argparse
from pathlib import Path
import re

from check_stock import require


def verify(log, patched):
    log = log.replace(b"\r", b"")
    starts = re.findall(rb"^I/am_proc_start\( *\d+\): \[0,(\d+),(\d+),"
                        rb"com\.android\.providers\.media\.module,", log, re.M)
    require(len(starts) == 1, "expected one MediaProvider process")
    pid, uid = starts[0]
    require(10000 <= int(uid) < 20000 and re.search(
        rb"^I/am_proc_bound\( *\d+\): \[0," + pid +
        rb",com\.android\.providers\.media\.module\]$", log, re.M),
        "missing user 0 MediaProvider binding")
    tag = rb"/StorageManager\( *" + pid + rb"\): "
    rows = set(re.findall(b"^W" + tag + rb"MID4X10-quota-dir (.*)$", log, re.M))
    expected = set()
    errors = set()
    for i, suffix in enumerate((b"", b"/Android", b"/Android/media", b"/Download")):
        owner = uid if i == 3 else b"1023"
        project = b"1000" if patched and i != 3 else b"0"
        expected.add(b"%d uid=%s owner=%s project=%s requested=1000 inherit=0"
                     % (i, uid, owner, project))
        if not patched and i != 3:
            errors.add(b"Failed to set extended attributes for /storage/emulated/0" + suffix
                       + b" to set project id.: Operation not permitted")
    require(rows == expected, "missing or conflicting project, owner or inheritance evidence")
    failures = set(re.findall(b"^E" + tag + rb"(.*)$", log, re.M))
    require(failures == errors, "unexpected StorageManager errors for MediaProvider")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("patched", type=Path)
    args = parser.parse_args()
    try:
        verify(args.control.read_bytes(), False)
        verify(args.patched.read_bytes(), True)
    except ValueError as exc:
        parser.error(str(exc))
    print("PASS MediaProvider directory projects and permission errors in both captures")
