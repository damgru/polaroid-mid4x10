"""Check an optional Toybox priority snapshot from a disposable ARM VM."""
import argparse
from pathlib import Path
import re

from check_apkassets_time import process_starts
from check_stock import read_local, require


# Append to secure_guest.EARLY_HOME only in the two comparison runs.
# Keep process arguments, unrelated names and non-finalizer threads out of the log.
PROBE = (
    b"echo MID4X10-nice-start; ps -AT -o PID,TID,NI,CMD | "
    b"grep -E '^[ ]*[0-9]+ +[0-9]+ +-?[0-9]+ +FinalizerDaemon *$' "
    b"&& echo MID4X10-nice-end\n"
)


def snapshot(log):
    (server, ready), (launcher, started) = process_starts(log)
    ui = list(re.finditer(rb"^I/am_proc_start\( *(\d+)\): \[0,([1-9]\d*),\d+,com\.android\.systemui,",
                          log, re.M))
    require(len(ui) == 1 and ui[0][1] == server and ready < ui[0].start(), "ambiguous SystemUI")
    systemui = ui[0][2]
    require(systemui not in (server, launcher) and not re.search(
        rb"^I/am_proc_(?:start|died)\( *\d+\): \[\d+," + systemui + rb",",
        log[ui[0].end():], re.M), "SystemUI exited or PID reused")
    markers = list(re.finditer(rb"^MID4X10-nice-(start|end)\r*$", log, re.M))
    require([m[1] for m in markers] == [b"start", b"end"] and
            markers[0].start() > max(started, ui[0].end()), "missing or ambiguous priority snapshot")
    sample = log[markers[0].end():markers[1].start()]
    threads = set()
    result = {}
    targets = {"system_server": server, "SystemUI": systemui, "Launcher3": launcher}
    for name, pid in targets.items():
        rows = re.findall(rb"^ *" + pid + rb" +([1-9]\d*) +(-?\d+) +FinalizerDaemon *\r*$", sample, re.M)
        require(len(rows) == 1, f"expected one finalizer for {name}")
        tid, nice = rows[0]
        require(tid not in targets.values() and tid not in threads, "invalid finalizer TID")
        threads.add(tid)
        result[name] = int(nice)
        require(-20 <= result[name] <= 19, "invalid nice value")
    return result


def at_sample(log):
    """Report one completed observation even if the desktop later crashed."""
    ends = list(re.finditer(rb"^MID4X10-nice-end\r*\n", log, re.M))
    require(len(ends) == 1 and len(re.findall(rb"^MID4X10-nice-start\r*$", log, re.M)) == 1,
            "ambiguous or incomplete snapshot")
    return snapshot(log[:ends[0].end()])


def compare(control, trial, *, sample_only=False):
    read = at_sample if sample_only else snapshot
    before, after = read(control), read(trial)
    require(any(value > 0 for value in before.values()), "no positive nice value in control")
    require(after == {name: min(0, value) for name, value in before.items()},
            "guest finalizer priorities differ from prediction")
    return before, after


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("trial", type=Path)
    parser.add_argument("--sample-only", action="store_true", help="ignore events after the priority snapshot")
    args = parser.parse_args()
    if args.sample_only:
        print("Priority samples only, subsequent desktop failures are excluded")
    for label, values in zip(("control", "trial"), compare(
            read_local(args.control, 128 << 20), read_local(args.trial, 128 << 20), sample_only=args.sample_only)):
        print(label, values)
