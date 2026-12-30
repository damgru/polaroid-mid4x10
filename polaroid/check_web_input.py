"""Compare six seconds of released client PCM with the resumed mixer and HAL.

Client seconds count consumed 48 kHz frames. Mixer seconds count submitted
44.1 kHz frames. Their boundaries need not coincide.
"""
import argparse
import json
from pathlib import Path
import re

from check_framework_boot import service_pid
from check_stock import read_local, require
from check_web_feed import measure as measure_feed
from check_webview_probe import STAMP


BLOCK = 4800
FRAMES = BLOCK * 60


def check_bounds(first, last, longest, mask):
    """Bound the longest interior zero run using occupied 100 ms blocks."""
    active = [i for i in range(60) if not mask & (1 << i)]
    require(0 <= first <= last < FRAMES and active and
            active[0] == first // BLOCK and active[-1] == last // BLOCK,
            "inconsistent input endpoints or silence mask")
    # Any zero run can span the intervening silent blocks plus part of
    # either occupied neighbor. Both nonzero endpoints lie inside the clip.
    if len(active) == 1:
        lower, upper = 0, max(0, last - first - 1)
    else:
        lower = max((b - a - 1) * BLOCK for a, b in zip(active, active[1:]))
        upper = max(min(last, (b + 1) * BLOCK - 1) - max(first, a * BLOCK) - 1
                    for a, b in zip(active, active[1:]))
    require(lower <= longest <= upper, "impossible longest input gap")


def measure(log, *, timeout=False):
    report = measure_feed(log, timeout=timeout)
    require(report["released_frames"] >= FRAMES, "short client interval")
    # measure_feed already checked the activity, its unique boundaries,
    # its six MidFeed rows and the HAL close within those boundaries.
    uid, pid = re.search(STAMP + rb"(1\d{4}) +([1-9]\d*) +\2 I MidWebVideo: START\r?$", log, re.M).groups()
    main = STAMP + uid + rb" +" + pid + rb" +" + pid + rb" I MidWebVideo: "
    begin = re.search(main + rb"WINDOW_FIRST\r?$", log, re.M)
    end = re.search(main + (rb"FAIL timeout" if timeout else rb"WINDOW_LAST") + rb"\r?$", log, re.M)
    phase = log[begin.end():end.start()]
    prefix = STAMP + rb"1041 +" + service_pid(log, b"audioserver") + rb" +"
    sixth = re.search(prefix + rb"([1-9]\d*) I AudioFlinger *: MidFeed second=6 [^\n]*$", phase, re.M)
    row = re.search(prefix + sixth[1] + rb" I AudioFlinger *: MidInput port=([1-9]\d*) rate=48000 "
                    rb"channels=([12]) bytes=([24]) frames=288000 first=(\d+) last=(\d+) "
                    rb"longest=(\d+) blocks=([0-9a-f]{15})\r?$", phase, re.M)
    require(row and phase.count(b"MidInput") == 1 and sixth.end() < row.start()
            and row.end() < phase.index(b"teardownIo: closing PCM devices"),
            "missing, misplaced or ambiguous input trace")
    port, channels, width, first, last, longest = map(int, row.groups()[:-1])
    require(port == report["feed"]["port"], "unexpected input port")
    mask = int(row[7], 16)
    check_bounds(first, last, longest, mask)
    seconds = [dict(second=i + 1, silence_ms=100 * ((mask >> (10 * i)) & 1023).bit_count())
               for i in range(6)]
    report["input"] = dict(port=port, rate=48000, channels=channels, bytes=width, frames=FRAMES,
                           first=first, last=last, longest=longest, longest_ms=longest / 48,
                           blocks=row[7].decode(), seconds=seconds)
    return report


def check_console(description, reader):
    """Apply the same playback verdict to both PCM observation points."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("console", type=Path)
    parser.add_argument("--diagnose-timeout", action="store_true",
                        help="report an ended clip missing its final window and exit with failure")
    args = parser.parse_args()
    report = reader(read_local(args.console, 16 << 20), timeout=args.diagnose_timeout)
    print(json.dumps(report))
    if (args.diagnose_timeout or report["mixer"]["minimum_interior_silence_ms"]
            or report["hal"]["reported_skips"] or report["hal"]["reported_drops"]
            or report["input"]["longest"] >= BLOCK):
        raise SystemExit(1)


if __name__ == "__main__":
    check_console(__doc__, measure)
