"""Verify a disposable virtual SD round trip and optionally two recovery DB opens."""
import argparse
from pathlib import Path
import re

from check_stock import require
from ram.secure_guest import check_sd_io
from storage_trace import LINE


PREFIX = b"MID4X10-public-"
PHASES = b"guest created loop verified partitioned mounted written unmounted readback detached".split()
VOLUME = rb"([0-9a-fA-F]{4}-[0-9a-fA-F]{4})"
RECOVERY = (
    (b"MediaProvider", re.compile(rb"attachVolume\(\) called for " + VOLUME + rb" with state:mounted")),
    (b"FuseDaemon", re.compile(rb"Leveldb connection established for :" + VOLUME)),
    (b"DatabaseBackupAndRecovery", re.compile(rb"Successfully set up backup and recovery for volume: " + VOLUME)),
)


def recovery_open(lines):
    events = []
    for line in lines:
        record = LINE.fullmatch(line)
        if not record:
            continue
        sec, ms, pid, tid, tag, body = record.groups()
        if ((tag == b"FuseDaemon" and body.startswith(b"Leveldb connection failed for :"))
                or (tag == b"DatabaseBackupAndRecovery" and body.startswith(b"Failure in setting up backup"))):
            raise ValueError("recovery setup failure during mount")
        for expected, pattern in RECOVERY:
            match = pattern.fullmatch(body)
            if tag == expected and match:
                events.append((tag, pid, tid, match[1].lower(), int(sec) * 1000 + int(ms)))
    require([e[0] for e in events] == [tag for tag, _ in RECOVERY],
            "expected one public attach, native open and Java success per mount")
    require(len({e[1:4] for e in events}) == 1, "mixed recovery processes, threads or volumes")
    require(events[0][-1] <= events[1][-1] <= events[2][-1], "recovery events out of order")
    return events[0][3]


def verify(log, *, recovery=False):
    check_sd_io(log)
    lines = log.splitlines()
    require(b"MID-public-failed" not in lines and b"FATAL EXCEPTION IN SYSTEM PROCESS" not in log
            and b"Kernel panic" not in log, "guest reported failure")
    markers = [(i, line[len(PREFIX):]) for i, line in enumerate(lines) if line.startswith(PREFIX)]
    require([phase for _, phase in markers] == PHASES, "incomplete or ambiguous virtual SD round trip")
    if recovery:
        positions = {phase: i for i, phase in markers}
        first = recovery_open(lines[positions[b"verified"]:positions[b"unmounted"]])
        second = recovery_open(lines[positions[b"unmounted"]:positions[b"detached"]])
        require(first == second, "public volume changed across remount")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--recovery", action="store_true", help="require both native and Java setup twice")
    args = parser.parse_args()
    try:
        verify(args.log.read_bytes(), recovery=args.recovery)
    except ValueError as exc:
        parser.error(str(exc))
    print("PASS virtual SD write, remount, readback and detach")
    if args.recovery:
        print("PASS public recovery DB opened on both mounts")
