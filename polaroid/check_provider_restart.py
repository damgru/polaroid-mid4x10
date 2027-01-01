"""Require a new MediaProvider, FUSE session and successful Downloads readback."""
import argparse
from pathlib import Path
import re

from check_download_probe import verify as downloads
from check_stock import require
from storage_trace import LINE


def verify(log):
    downloads(log)
    lines = log.splitlines()
    markers = [(i, line) for i, line in enumerate(lines) if line.startswith(b"MID-provider-")]
    require(len(markers) == 2 and b"Kernel panic" not in log and b"FATAL EXCEPTION IN SYSTEM PROCESS" not in log,
            "incomplete restart or system failure")
    (start, before), (end, after) = markers
    old = re.fullmatch(rb"MID-provider-before=([1-9]\d*)", before)
    new = re.fullmatch(rb"MID-provider-after=([1-9]\d*)", after)
    require(old and new and old[1] != new[1] and lines.index(b"MID4X10-download-ok") < start
            and end < lines.index(b"MID4X10-download-remove"), "expected provider replacement between operations")
    sequence = []
    servers = set()
    # The guest checks pidof once more just before the second success marker.
    finish = lines.index(b"MID4X10-download-ok", end + 1)
    for index in range(start + 1, finish):
        line = lines[index]
        if index == end:
            require(len(sequence) == 4, "replacement not ready before readback")
        record = LINE.fullmatch(line)
        if not record:
            continue
        sec, ms, pid, _, tag, message = record.groups()
        when = int(sec) * 1000 + int(ms)
        if tag in (b"am_proc_died", b"am_proc_bound"):
            match = re.fullmatch(rb"\[0,(\d+),com\.android\.providers\.media\.module(,-?\d+,-?\d+)?\]", message)
            if match:
                require(bool(match[2]) == (tag == b"am_proc_died"), "invalid provider lifecycle record")
                servers.add(pid)
                sequence.append((when, tag, match[1]))
        elif ((tag == b"ExternalStorageServiceImpl" and message == b"Starting session for id: emulated;0")
              or (tag == b"FuseDaemonThread" and message == b"Starting thread for emulated;0 ...")):
            sequence.append((when, tag, pid))
    require([(tag, pid) for _, tag, pid in sequence] == [
        (b"am_proc_died", old[1]), (b"am_proc_bound", new[1]),
        (b"ExternalStorageServiceImpl", new[1]), (b"FuseDaemonThread", new[1])],
        "expected one provider death, replacement bind and new FUSE session")
    require(len(servers) == 1, "system process changed during recovery")
    times = [entry[0] for entry in sequence]
    require(times == sorted(times), "unordered provider recovery")
    return times[-1] - times[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    try:
        elapsed = verify(parser.parse_args().log.read_bytes())
    except ValueError as exc:
        parser.error(str(exc))
    print(f"PASS provider death to FUSE thread {elapsed} ms, Downloads readback and deletion")
