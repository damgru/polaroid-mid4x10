#!/usr/bin/env python3
"""Measure runnable delay during completed AssetManager deletions in system_server or Launcher3."""
import argparse
from pathlib import Path
import re
from typing import NamedTuple

from check_apkassets_time import process_starts
from check_stock import read_local, require


class Timing(NamedTuple):
    wall_us: int
    cpu_us: int
    runqueue_us: int | None
    margin_us: int | None

    @property
    def min_wait_us(self):
        # The two scheduler reads bracket the timed operation. All delay
        # outside it could have occurred while taking those readings.
        if self.runqueue_us is None:
            return None
        return max(0, self.runqueue_us - self.margin_us)


def slowest(log, *, launcher=False):
    starts = list(re.finditer(rb"^I/boot_progress_system_run\( *([1-9]\d*)\): \d+\r*$", log, re.M))
    require(len(starts) == 1, "expected one system_server startup")
    pid, offset = starts[0][1], starts[0].end()
    if launcher:
        (ams, ready), (home, start) = process_starts(log)
        require(ams == pid and offset < ready, "inconsistent system_server startup")
        pid, offset = home, start
    records = re.compile(rb"^W/AssetManagerTime\( *" + pid + rb"\):([^\n]*)$", re.M)
    samples = []
    for record in records.finditer(log, offset):
        fields = re.fullmatch(rb" first=[01] wall_us=(\d+) cpu_us=(\d+)"
                              rb"(?: runqueue_us=(-1|\d+) margin_us=(\d+))?\r*", record[1])
        require(fields, "malformed AssetManager timing")
        wall, cpu = int(fields[1]), int(fields[2])
        queue = None if fields[3] in (None, b"-1") else int(fields[3])
        margin = None if fields[4] is None else int(fields[4])
        sample = Timing(wall, cpu, queue, margin)
        # Allow small skew between independent CPU and monotonic clocks.
        require((sample.min_wait_us or 0) <= wall and cpu + (sample.min_wait_us or 0) <= wall + 2,
                "inconsistent AssetManager timing")
        if wall >= 250000:
            samples.append(sample)
    require(samples, "no slow completed AssetManager deletion for the selected process")
    return max(samples, key=lambda x: x.wall_us)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("--launcher", action="store_true", help="measure Launcher3 instead of system_server")
    args = parser.parse_args()
    timing = slowest(read_local(args.console, 128 << 20), launcher=args.launcher)
    print("Launcher3" if args.launcher else "system_server", timing, f"min_wait_us={timing.min_wait_us}")
