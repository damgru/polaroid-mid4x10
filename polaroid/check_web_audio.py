"""Measure resumed WebView client submissions, independently of the playback verdict."""
import argparse
import json
from pathlib import Path
import re

from check_stock import read_local, require
from check_webview_probe import STAMP


def mixer_report(phase, pid):
    """Count complete 100 ms blocks on one 44.1 kHz stereo output thread."""
    prefix = STAMP + rb"1041 +" + pid + rb" +([1-9]\d*) I AudioFlinger *: MidTone "
    rows = list(re.finditer(prefix + rb"(begin|progress|standby) frames=(\d+) low=(\d+) high=(\d+) "
                            rb"silence=(\d+) other=(\d+)\r?$", phase, re.M))
    require(len(rows) >= 2 and phase.count(b"MidTone ") == len(rows), "missing or invalid mixer trace")
    require(rows[0][2] == b"begin" and rows[-1][2] == b"standby", "incomplete mixer interval")
    previous = [0] * 4
    for index, row in enumerate(rows):
        frames, *counts = map(int, row.groups()[2:])
        require(row[1] == rows[0][1] and sum(counts) == frames // 4410 and
                all(x >= y for x, y in zip(counts, previous)), "inconsistent mixer counters")
        if index < len(rows) - 1:
            require(row[2] == (b"begin" if index == 0 else b"progress") and frames == index * 44100,
                    "missing or repeated mixer interval")
        else:
            require(frames > 0 and frames // 44100 == index - 1, "inconsistent mixer end")
        previous = counts
    result = dict(frames=frames, low=counts[0], high=counts[1], silence=counts[2],
                  other=counts[3], partial_frames=frames % 4410)
    # Older PCM16-only meters did not report sink metadata.
    if b"MidSink " in phase:
        sink = re.search(prefix.removesuffix(b"MidTone ") +
                         rb"MidSink rate=44100 format=(0x[15]) channels=2 size=([48]) "
                         rb"requested=(\d+) written=(\d+) pipe=([01])\r?$", phase, re.M)
        require(phase.count(b"MidSink ") == 1 and sink and sink.end() < rows[0].start()
                and sink[1] == rows[0][1], "ambiguous mixer sink")
        size, requested, written = map(int, sink.groups()[2:5])
        require(size == (4 if sink[2] == b"0x1" else 8) and 0 < written <= requested
                and written % size == 0 and written // size <= frames, "invalid mixer write")
        result.update(format="pcm16" if size == 4 else "float", pipe=sink[6] == b"1")
    return result


def hal_report(phase, pid, output):
    """Count reported skips on the primary worker, without inferring audible frames."""
    require(output.get("pipe") is False, "expected direct mixer writes")
    prefix = STAMP + rb"1041 +" + pid + rb" +([1-9]\d*) D AHAL_"
    close = list(re.finditer(prefix + rb"StreamAlsaMonoPipe: teardownIo: closing PCM devices\r?$", phase, re.M))
    require(len(close) == 1 and close[0].start() > phase.index(b"MidTone standby ")
            and phase.count(b"teardownIo: closing PCM devices") == 1, "missing or ambiguous HAL shutdown")
    skips = list(re.finditer(prefix + rb"StreamPrimary: transfer: skipping transfer \(([1-9]\d*) frames\)\r?$",
                             phase, re.M))
    require(len(skips) == phase.count(b"skipping transfer") and
            all(r[1] == close[0][1] and r.end() < close[0].start() for r in skips), "unverified HAL skip")
    frames = sum(int(r[2]) for r in skips)
    require(frames <= output["frames"], "more skips than mixer submissions")
    require(not re.search(rb"incomplete data sent, dropping|Error writing into ALSA|"
                          rb"Error while reading from the pipe|Error writing into the pipe", phase),
            "additional HAL loss or IO error")
    return dict(reported_skips=len(skips), reported_skipped_frames=frames)


def measure(log, *, mixer=False, hal=False):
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
    result = {"burst_frames": int(burst[1]), "released_frames": int(frames[1]), "media_callback": bool(active)}
    if mixer or hal:
        from check_framework_boot import service_pid
        result["mixer"] = mixer_report(phase, service_pid(log, b"audioserver"))
        if hal:
            result["hal"] = hal_report(phase, service_pid(log, b"vendor.audio-hal-aidl"), result["mixer"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    parser.add_argument("--mixer", action="store_true", help="also require one complete MidTone output interval")
    parser.add_argument("--hal", action="store_true", help="include mixer and reported HAL skips through PCM close")
    args = parser.parse_args()
    print(json.dumps(measure(read_local(args.console, 16 << 20), mixer=args.mixer, hal=args.hal)))
