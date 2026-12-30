"""Compare the first six seconds of resumed AAudio callbacks and AudioFlinger input.

Matching endpoints, silence masks and gaps do not imply sample identity.
"""
import re

from check_stock import require
from check_web_input import FRAMES, check_console, measure as measure_input
from check_webview_probe import STAMP


def measure(log, *, timeout=False):
    report = measure_input(log, timeout=timeout)
    # The input reader has verified the unique resumption and its AAudio worker.
    uid, pid = re.search(STAMP + rb"(1\d{4}) +([1-9]\d*) +\2 I MidWebVideo: START\r?$", log, re.M).groups()
    app = STAMP + uid + rb" +" + pid + rb" +"
    main = app + pid + rb" I MidWebVideo: "
    begin = re.search(main + rb"WINDOW_FIRST\r?$", log, re.M)
    end = re.search(main + (rb"FAIL timeout" if timeout else rb"WINDOW_LAST") + rb"\r?$", log, re.M)
    phase = log[begin.end():end.start()]
    opened = re.search(app + rb"([1-9]\d*) I AAudio +: AAudioStreamBuilder_openStream\(\) "
                       rb"returns 0 = AAUDIO_OK for s#([1-9]\d*) -+\r?$", phase, re.M)
    worker, stream = opened.groups()
    stopped = re.search(app + worker + rb" D AAudio +: AAudioStream_requestStop\(s#" + stream +
                        rb"\) called\r?$", phase, re.M)
    # A callback runs on the audio thread, independently of the open/stop thread.
    row = re.search(app + rb"([1-9]\d*) I AAudio +: MidCallback stream=" + stream +
                    rb" rate=48000 channels=([12]) bytes=([24]) frames=288000 first=(\d+) last=(\d+) "
                    rb"longest=(\d+) blocks=([0-9a-f]{15}) calls=([1-9]\d*)\r?$", phase, re.M)
    require(row and phase.count(b"MidCallback") == 1 and opened.end() < row.start()
            and row.end() < stopped.start() and row[1] != pid,
            "missing, misplaced or ambiguous AAudio callback trace")
    require(int(stream) <= 0x7fffffff and int(row[1]) <= 0x7fffffff and int(row[8]) <= FRAMES,
            "invalid callback identity or count")
    callback = dict(rate=48000, channels=int(row[2]), bytes=int(row[3]), frames=FRAMES,
                    first=int(row[4]), last=int(row[5]), longest=int(row[6]), blocks=row[7].decode())
    for key, value in callback.items():
        require(value == report["input"][key], f"callback and AudioFlinger input disagree on {key}")
    report["callback"] = dict(callback, stream=int(stream), calls=int(row[8]))
    return report


if __name__ == "__main__":
    check_console(__doc__, measure)
