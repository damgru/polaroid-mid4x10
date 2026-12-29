#!/usr/bin/env python3
"""Summarize completed ApkAssets cleanup calls in one private ARM guest console."""
import argparse
from pathlib import Path
import re
from typing import NamedTuple

from check_stock import read_local, require


class Timing(NamedTuple):
    wall_us: int
    cpu_us: int
    enter_us: int
    callback_us: int
    release_us: int


class ScheduledTiming(NamedTuple):
    cleanup: Timing
    runqueue_us: int | None
    margin_us: int | None

    @property
    def min_wait_us(self):
        if self.runqueue_us is None:
            return None
        return max(0, self.runqueue_us - self.margin_us)


def process_starts(log):
    """Match the original AMS and Launcher3 and reject restarts."""
    ready = list(re.finditer(rb"^I/boot_progress_ams_ready\( *([1-9]\d*)\): \d+\r*$", log, re.M))
    require(len(ready) == 1, "expected one AMS startup")
    server = ready[0][1]
    starts = list(re.finditer(rb"^I/am_proc_start\( *(\d+)\): \[0,([1-9]\d*),\d+,com\.android\.launcher3,",
                              log, re.M))
    require(len(starts) == 1 and starts[0][1] == server and starts[0][2] != server
            and ready[0].end() < starts[0].start(), "ambiguous Launcher3 startup")
    launcher = starts[0][2]
    require(not re.search(rb"^I/am_proc_(?:start|died)\( *\d+\): \[\d+," + launcher + rb",",
                          log[starts[0].end():], re.M), "Launcher3 exited or PID reused")
    return (server, ready[0].end()), (launcher, starts[0].end())


def before_launcher_timeout(log):
    """Select only completed samples logged before the original Launcher's fatal report."""
    start = re.search(rb"^I/am_proc_start\( *\d+\): \[0,([1-9]\d*),\d+,com\.android\.launcher3,",
                      log, re.M)
    require(start, "missing Launcher3 startup")
    pid = start[1]
    line = rb"^E/AndroidRuntime\( *" + pid + rb"\): "
    fatal = re.compile(line + rb"FATAL EXCEPTION: ", re.M).search(log, start.end())
    require(fatal, "missing Launcher3 crash")
    stack = (rb"FinalizerWatchdogDaemon\r*\n"
             + line + rb"Process: com\.android\.launcher3, PID: " + pid + rb"\r*\n"
             + line + rb"java\.util\.concurrent\.TimeoutException: android\.content\.res\."
             rb"ApkAssets\.finalize\(\) timed out after 10 seconds\r*\n"
             + line + rb"[ \t]+at android\.content\.res\.ApkAssets\.nativeDestroy\(Native Method\)\r*\n")
    require(re.compile(stack, re.M).match(log, fatal.end()), "unexpected Launcher3 crash")
    prefix = log[:fatal.start()]
    process_starts(prefix)
    return prefix


def slowest(log, *, scheduler=False):
    """Report only samples attributable to the original AMS and Launcher3."""
    (server, ready), (launcher, start) = process_starts(log)
    result = {}
    for name, pid, offset in (("system_server", server, ready),
                              ("Launcher3", launcher, start)):
        samples = []
        for record in re.finditer(rb"^W/ApkAssetsTime\( *" + pid + rb"\): ([^\r\n]*)\r*$", log[offset:], re.M):
            fields = re.fullmatch(rb"first=([01]) wall_us=(\d+) cpu_us=(\d+) enter_us=(\d+) "
                                  rb"callback_us=(\d+) release_us=(\d+)"
                                  rb"(?: runqueue_us=(-1|\d+) margin_us=(\d+))?", record[1])
            require(fields, "incomplete cleanup timing")
            sample = Timing(*map(int, fields.groups()[1:6]))
            # Each interval is independently rounded to integer microseconds.
            require(abs(sum(sample[2:]) - sample.wall_us) <= 3, "inconsistent cleanup phases")
            queue = None if fields[7] in (None, b"-1") else int(fields[7])
            margin = None if fields[8] is None else int(fields[8])
            timed = ScheduledTiming(sample, queue, margin)
            if queue is not None:
                require(timed.min_wait_us <= sample.wall_us and
                        timed.min_wait_us + sample.cpu_us <= sample.wall_us + 2,
                        "inconsistent scheduler timing")
            if sample.wall_us >= 250000:
                samples.append(timed)
        require(samples, f"no slow completed cleanup for {name}")
        longest = max(samples, key=lambda x: x.cleanup.wall_us)
        result[name] = longest if scheduler else longest.cleanup
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("--scheduler", action="store_true", help="include runnable delay when recorded")
    parser.add_argument("--before-launcher-timeout", action="store_true",
                        help="report completed samples before a Launcher3 ApkAssets fatal exception")
    args = parser.parse_args()
    log = read_local(args.console, 128 << 20)
    if args.before_launcher_timeout:
        log = before_launcher_timeout(log)
        print("Launcher3 ApkAssets watchdog failure, samples before fatal report only")
    for process, timing in slowest(log, scheduler=args.scheduler).items():
        if args.scheduler:
            print(process, timing, f"min_wait_us={timing.min_wait_us}")
        else:
            print(process, timing)
