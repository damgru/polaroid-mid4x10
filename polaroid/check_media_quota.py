#!/usr/bin/env python3
"""Verify Android user 0 StorageStats deltas in one disposable SD guest run."""
import argparse
from pathlib import Path
import re

from check_stock import require


def verify(log):
    events = [line for line in log.splitlines() if line.startswith(b"MID4X10-media-")]
    require(len(events) == 16, "expected one complete probe")
    match = re.fullmatch(rb"MID4X10-media-directory (8|16)", events.pop(2))
    require(match, "expected one allocated test directory")
    directory = int(match[1]) * 512
    sizes = []
    for line, ext, kib in zip(events[2:6], b"txt mp3 mp4 jpg".split(), (64, 128, 256, 512)):
        match = re.fullmatch(rb"MID4X10-media-blocks " + ext + rb" ([0-9]{1,10})", line)
        require(match, "expected ordered allocated block counts")
        size = int(match[1]) * 512
        require(size in (kib * 1024, kib * 1024 + 4096), "unexpected file allocation")
        sizes.append(size)
    del events[2:6]
    phases = b"start written text empty clean pass".split()
    require(events[::2] ==
            [b"MID4X10-media-" + name for name in phases], "missing, repeated or failed media probe")
    samples = []
    for line in events[1:10:2]:
        require(re.fullmatch(rb"MID4X10-media-bytes(?: [0-9]{1,19}){4}", line),
                "expected total, audio, video and image byte counts")
        values = tuple(map(int, line.split()[1:]))
        require(sum(values[1:]) <= values[0] < 2**63, "invalid external storage totals")
        samples.append(values)
    base, written, text, empty, clean = samples
    for sample, expected in (
            (written, (directory + sum(sizes), *sizes[1:])),
            (text, (directory + sizes[0], 0, 0, 0)),
            (empty, (directory, 0, 0, 0)),
            (clean, (0, 0, 0, 0))):
        require(all(actual - before == delta for actual, before, delta in zip(sample, base, expected)),
                "unexpected storage delta or incomplete release")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    try:
        verify(parser.parse_args().log.read_bytes())
    except ValueError as exc:
        parser.error(str(exc))
    print("PASS Android external storage charges for text, audio, video and image files and release")
