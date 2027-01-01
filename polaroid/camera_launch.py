"""Report sampled WindowManager waits during DW Camera2 launches, without raw logs."""
import argparse
from pathlib import Path
import re

from storage_trace import LINE
from tee_camera import MODE, PID, SUITE_END

START = re.compile(
    rb"\[0,(\d+),\d+,org\.mid4x10\.camera2probe,next-top-activity,"
    rb"\{org\.mid4x10\.camera2probe/org\.mid4x10\.camera2probe\.Probe\}\]")
WAIT = re.compile(
    rb"\[system_server,1,ActivityManager:procStart,(\d+),ActivityTaskManagerService\.java,\d+,"
    rb"void com\.android\.server\.wm\.ActivityTaskManagerService\$LocalService\.onProcessMapped"
    rb"\(int, com\.android\.server\.wm\.WindowProcessController\),AbsAppSnapshotController\.java,\d+,"
    rb"void com\.android\.server\.wm\.AbsAppSnapshotController\.lambda\$recordSnapshotInner\$\d+"
    rb"\(com\.android\.server\.wm\.WindowContainer, java\.util\.function\.Consumer, "
    rb"android\.window\.TaskSnapshot\),\d+\]")


BOUND = re.compile(rb"\[0,(\d+),org\.mid4x10\.camera2probe\]")


def bind_intervals(log):
    """Time from process start to system_server binding, before app initialization."""
    mode = launch = elapsed = None
    for line in log.splitlines(keepends=True):
        marker = MODE.fullmatch(line)
        if marker or SUITE_END.fullmatch(line):
            mode = marker[1] if marker else None
            launch = elapsed = None
            continue
        if mode not in (b"burst", b"jpeg", b"repeat", b"paired", b"window"):
            continue
        client = PID.fullmatch(line.rstrip(b"\r\n"))
        if client:
            if launch and client[1] == launch[0] and elapsed is not None:
                yield mode.decode(), elapsed
            mode = None
            continue
        record = LINE.fullmatch(line.rstrip(b"\r\n"))
        if not record:
            continue
        sec, ms, server, _, tag, body = record.groups()
        now = int(sec) * 1000 + int(ms)
        if tag == b"am_proc_start" and (start := START.fullmatch(body)):
            if launch:
                mode = None  # Ambiguous restart within one launch attempt.
            launch = start[1], server, now
        elif tag == b"am_proc_bound" and launch and (bound := BOUND.fullmatch(body)):
            if (bound[1], server) != launch[:2] or now < launch[2] or elapsed is not None:
                mode = None
            elapsed = now - launch[2]


def snapshot_waits(log):
    """Match only the launch between the suite mode and the confirmed app PID."""
    mode = launch = wait = None
    for line in log.splitlines(keepends=True):
        marker = MODE.fullmatch(line)
        if marker:
            mode = marker[1]
            launch = wait = None
            continue
        if mode not in (b"burst", b"jpeg", b"repeat", b"paired", b"window"):
            continue
        client = PID.fullmatch(line.rstrip(b"\r\n"))
        if client:
            if launch and client[1] == launch[0] and wait:
                yield mode.decode(), wait
            mode = None
            continue
        record = LINE.fullmatch(line.rstrip(b"\r\n"))
        if not record:
            continue
        sec, ms, pid, tid, tag, body = record.groups()
        now = int(sec) * 1000 + int(ms)
        if tag == b"am_proc_start":
            camera = START.fullmatch(body)
            if camera:
                launch = camera[1], pid, tid, now
                wait = None
            elif launch and launch[1:3] == (pid, tid) and not wait:
                launch = None
        elif tag == b"dvm_lock_sample" and launch and launch[1:3] == (pid, tid):
            sample = WAIT.fullmatch(body)
            if sample and 0 < int(sample[1]) <= now - launch[3]:
                wait = int(sample[1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("--bind", action="store_true", help="also report process start to bind intervals")
    args = parser.parse_args()
    log = args.console.read_bytes()
    matches = list(snapshot_waits(log))
    print(f"Matched snapshot lock samples: {len(matches)}")
    for mode, ms in matches:
        print(f"{mode} {ms} ms")
    if args.bind:
        intervals = list(bind_intervals(log))
        print(f"Matched process bindings: {len(intervals)}")
        for mode, ms in intervals:
            print(f"{mode} start to bind {ms} ms")
