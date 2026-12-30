"""Compare mixer silence with AudioFlinger feed decisions on a resumed Opus stream.

A decision belongs to the second of output already submitted at its start.
A mix may cross a boundary. The comparison cannot assign a cause to a gap.
"""
import argparse
import json
from pathlib import Path
import re

from check_framework_boot import service_pid
from check_stock import read_local, require
from check_web_audio import measure as measure_audio
from check_webview_probe import STAMP


def measure(log, *, timeout=False):
    """Report the first six full seconds of the verified resumed mixer interval."""
    report = measure_audio(log, gaps=True, timeout=timeout, report_losses=True)
    # Reuse the unique activity, boundaries and stop validated by measure_audio.
    start = re.search(STAMP + rb"(1\d{4}) +([1-9]\d*) +\2 I MidWebVideo: START\r?$", log, re.M)
    uid, pid = start.groups()
    app = STAMP + uid + rb" +" + pid + rb" +"
    main = app + pid + rb" I MidWebVideo: "
    first = re.search(main + rb"WINDOW_FIRST\r?$", log, re.M)
    last = re.search(main + (rb"FAIL timeout" if timeout else rb"WINDOW_LAST") + rb"\r?$", log, re.M)
    phase = log[first.end():last.start()]
    stop = re.search(app + rb"\d+ D AudioTrack: stop\(([1-9]\d*)\): called with ", phase, re.M)
    require(stop and int(stop[1]) <= 0x7fffffff, "invalid resumed AudioTrack port")

    # The mixer report has checked every checkpoint and its cumulative totals.
    prefix = STAMP + rb"1041 +" + service_pid(log, b"audioserver") + rb" +"
    standby = re.search(prefix + rb"([1-9]\d*) I AudioFlinger *: MidTone standby [^\n]*$", phase, re.M)
    thread = prefix + standby[1] + rb" I AudioFlinger *: "
    silence = re.findall(thread + rb"MidTone progress [^\n]* silence=(\d+) other=\d+\r?$", phase, re.M)
    require(len(silence) >= 6, "expected six full seconds of mixer output")
    rows = list(re.finditer(thread + rb"MidFeed second=([1-6]) port=([1-9]\d*) rate=48000 "
                            rb"mixed=(\d+) short=(\d+) empty=(\d+) partial=(\d+)\r?$", phase, re.M))
    require(len(rows) == phase.count(b"MidFeed") == 6 and
            standby.end() < rows[0].start() and rows[-1].end() < phase.index(b"teardownIo: closing PCM devices"),
            "missing, misplaced or ambiguous mixer feed records")

    seconds = []
    previous = 0
    for index, row in enumerate(rows, 1):
        require(int(row[1]) == index and row[2] == stop[1], "unexpected feed interval or port")
        mixed, short, empty, partial = map(int, row.groups()[2:])
        require(short <= mixed and max(mixed, empty, partial) <= 0xffffffff, "invalid feed counters")
        current = int(silence[index - 1])
        seconds.append(dict(second=index, silence_ms=(current - previous) * 100,
                            mixed=mixed, short=short, empty=empty, partial=partial))
        previous = current
    require(any(s["mixed"] for s in seconds), "missing ready mix decisions")
    report["feed"] = dict(port=int(stop[1]), rate=48000, seconds=seconds)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("--diagnose-timeout", action="store_true",
                        help="report an ended clip missing its final window and exit with failure")
    args = parser.parse_args()
    report = measure(read_local(args.console, 16 << 20), timeout=args.diagnose_timeout)
    print(json.dumps(report))
    if (args.diagnose_timeout or report["mixer"]["minimum_interior_silence_ms"]
            or report["hal"]["reported_skips"] or report["hal"]["reported_drops"]):
        raise SystemExit(1)
