#!/usr/bin/env python3
"""Check both halves of a MediaStore Downloads run in a private QEMU log."""
import argparse
from pathlib import Path
import re

from check_stock import require


def verify(log):
    lines = log.splitlines()
    markers = [line for line in lines if line.startswith(b"MID4X10-download-")]
    require(len(markers) == 8, "expected two complete Downloads observations")
    pids = []
    for index, (action, result) in enumerate(((b"publish", b"published"), (b"remove", b"deleted"))):
        start, pid, end, status = markers[index * 4:index * 4 + 4]
        require(start == b"MID4X10-download-" + action and end == b"MID4X10-download-" + result
                and status == b"MID4X10-download-ok", "unexpected Downloads phase")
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
    try:
        verify(parser.parse_args().log.read_bytes())
    except ValueError as exc:
        parser.error(str(exc))
    print("PASS MediaStore Downloads published, reopened in another process and deleted")
