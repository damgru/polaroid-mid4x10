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


def slowest(log):
    """Report only samples attributable to the original AMS and Launcher3."""
    (server, ready), (launcher, start) = process_starts(log)
    result = {}
    for name, pid, offset in (("system_server", server, ready),
                              ("Launcher3", launcher, start)):
        samples = []
        for record in re.finditer(rb"^W/ApkAssetsTime\( *" + pid + rb"\): ([^\r\n]*)\r*$", log[offset:], re.M):
            fields = re.fullmatch(rb"first=([01]) wall_us=(\d+) cpu_us=(\d+) enter_us=(\d+) "
                                  rb"callback_us=(\d+) release_us=(\d+)", record[1])
            require(fields, "incomplete cleanup timing")
            sample = Timing(*map(int, fields.groups()[1:]))
            # Each interval is independently rounded to integer microseconds.
            require(abs(sum(sample[2:]) - sample.wall_us) <= 3, "inconsistent cleanup phases")
            if sample.wall_us >= 250000:
                samples.append(sample)
        require(samples, f"no slow completed cleanup for {name}")
        result[name] = max(samples, key=lambda x: x.wall_us)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    for process, timing in slowest(read_local(parser.parse_args().console, 128 << 20)).items():
        print(process, timing)
