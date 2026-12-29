"""Measure resumed WebView client submissions, independently of the playback verdict."""
import argparse
import json
from pathlib import Path
import re

from check_stock import read_local, require
from check_webview_probe import STAMP


def measure(log):
    def one(pattern, data):
        matches = list(re.finditer(pattern + rb"\r?$", data, re.M))
        require(len(matches) == 1, "missing or ambiguous WebView audio evidence")
        return matches[0]

    uid, pid = one(STAMP + rb"(1\d{4}) +([1-9]\d*) +\2 I MidWebVideo: START", log).groups()
    app = STAMP + uid + rb" +" + pid + rb" +"
    main = app + pid + rb" I "
    first = one(main + rb"MidWebVideo: WINDOW_FIRST", log)
    last = one(main + rb"MidWebVideo: WINDOW_LAST", log)
    decoded = one(main + rb"MidVideoDiag: OPUS_DECODED", log)
    require(first.end() < last.start() < decoded.start(), "invalid video boundaries")
    phase = log[first.end():last.start()]
    opened = one(app + rb"([1-9]\d*) I AAudio +: AAudioStreamBuilder_openStream\(\) "
                 rb"returns 0 = AAUDIO_OK for s#([1-9]\d*) -+", phase)
    tid, stream = opened.groups()
    worker = app + tid + rb" "
    burst = one(worker + rb"I AAudio +: AAudioStreamBuilder_openStream\(\) got Legacy, "
                rb"devIds = \[[0-9, ]+\], perf = NO, burst = ([1-9]\d*)", phase)
    started = one(worker + rb"D AAudio +: AAudioStream_requestStart\(s#" + stream + rb"\) returned 0 -+", phase)
    frames = one(worker + rb"D AudioTrack: stop\(\d+\): called with ([1-9]\d*) frames delivered", phase)
    stopped = re.search(worker + rb"D AAudio +: AAudioStream_requestStop\(s#" + stream + rb"\) called\r?$",
                        phase, re.M)
    require(stopped and burst.end() < opened.start() < started.start() < stopped.start() < frames.start(),
            "inconsistent resumed stream")
    require(not re.search(app + rb"\d+ E (?:AAudio|AudioTrack|AudioStreamTrack) *:", phase, re.M),
            "audio client error during resume")
    active = list(re.finditer(main + rb"MidVideoDiag: OPUS_MEDIA_ACTIVE\r?$", phase, re.M))
    require(len(active) <= 1, "duplicate media callback")
    require(len(re.findall(app + rb"\d+ I AAudio +: AAudioStreamBuilder_openStream\(\) returns ", phase, re.M)) == 1
            and len(re.findall(app + rb"\d+ D AudioTrack: stop\(", phase, re.M)) == 1,
            "ambiguous audio clients during resume")
    return {"burst_frames": int(burst[1]), "released_frames": int(frames[1]), "media_callback": bool(active)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    print(json.dumps(measure(read_local(parser.parse_args().console, 16 << 20))))
