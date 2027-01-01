"""Report slow AudioFlinger calls and separate watchdog events, not playback status."""
import argparse
import json
from pathlib import Path
import re

from check_stock import read_local, require


PHASES = ("total", "policy", "afWait", "create", "latency", "threadWait", "tail")
PREFIX = re.compile(rb"[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}"
                    rb" +1041 +([1-9][0-9]*) +([1-9][0-9]*) (.*)")
TIMING = re.compile(b"I AudioFlinger: MidCreateTrack start=([0-9]+)" + b"".join(
    b" " + phase.encode() + rb"=([0-9]+)/([0-9]+)" for phase in PHASES))
WATCHDOG = re.compile(rb"F TimeCheck: TimeCheck timeout for IAudioFlinger::createTrack "
                      rb"scheduled ([0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]+) on thread ([1-9][0-9]*)")


def report(logs, pid):
    """Read one audioserver lifetime, oldest rotation first. Never join on TID alone."""
    require(pid > 0, "expected a positive audioserver PID")
    calls, timeouts = [], []
    last_end = {}
    for data in logs:
        for line in data.splitlines():
            if b"MidCreateTrack" not in line and b"IAudioFlinger::createTrack" not in line:
                continue
            row = PREFIX.fullmatch(line)
            if not row or int(row[1]) != pid:
                continue
            message = row[3]
            timeout = WATCHDOG.fullmatch(message)
            if timeout:
                timeouts.append({"worker_tid": int(timeout[2]), "scheduled": timeout[1].decode()})
                continue
            if not message.startswith(b"I AudioFlinger: MidCreateTrack "):
                continue
            match = TIMING.fullmatch(message)
            require(match, "malformed MidCreateTrack measurement")
            tid = int(row[2])
            start, *values = map(int, match.groups())
            require(start >= last_end.get(tid, 0), "overlapping or reversed calls on one worker")
            require(values[0] >= 100000, "call below the probe threshold")
            last_end[tid] = start + values[0]
            call = {"worker_tid": tid, "start_us": start}
            for offset, key in enumerate(("wall_us", "cpu_us")):
                total, *parts = values[offset::2]
                require(sum(parts) <= total, "phase sum exceeds " + key)
                call[key] = dict(zip(PHASES, [total, *parts]), unmeasured=total - sum(parts))
            calls.append(call)
    require(calls or timeouts, "no createTrack measurements or watchdog events for this PID")
    return {"audioserver_pid": pid, "slow_calls": calls, "timecheck_timeouts": timeouts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", required=True, type=int, help="audioserver PID")
    parser.add_argument("logcat", nargs="+", type=Path, help="UID logcat, oldest first")
    args = parser.parse_args()
    print(json.dumps(report((read_local(p, 32 << 20) for p in args.logcat), args.pid), indent=2))
