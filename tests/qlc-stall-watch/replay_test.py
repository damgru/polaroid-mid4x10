#!/usr/bin/env python3
"""Replay the retained 2026-09-13 packets through the stall watcher's decisions."""
import pathlib
import sys

repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tools/qlc-stall-watch"))

from parse_segment import parse_segment  # noqa: E402
from reply_tracker import ReplyTracker  # noqa: E402

EVIDENCE = repo / "docs/evidence/2026-09-13-link-regression"
THRESHOLD = 0.300
TICK = 0.001


def replay(name):
    """Feed segments on a 1 ms clock as watch.py does; return overdue and answered events."""
    segments = [parse_segment(line) for line in (EVIDENCE / name).read_text().splitlines()]
    assert all(segments), name
    tracker = ReplyTracker(9998)
    overdue, answered = [], []
    now, index = segments[0].time, 0
    while index < len(segments):
        while index < len(segments) and segments[index].time <= now:
            reply = tracker.observe(segments[index])
            if reply:
                answered.append((reply[1], segments[index].time))
            index += 1
        late = tracker.overdue(now, THRESHOLD)
        if late:
            overdue.append((late[1], now))
        now += TICK
    return segments, overdue, answered


def main():
    segments, overdue, answered = replay("packet-event.txt")
    request = next(s.time for s in segments if s.destination.endswith(".9998") and s.length == 29 and s.time > segments[6].time)
    reply = next(s.time for s in segments if s.length == 62)
    assert len(overdue) == 1, overdue
    since, fired = overdue[0]
    assert since == request
    # Fires inside the stall, 300 ms after the request and before the reply leaves.
    assert THRESHOLD <= fired - since < THRESHOLD + 2 * TICK, fired - since
    assert fired < reply
    waits = [round(1000 * (done - start), 3) for start, done in answered]
    assert waits[-1] == 513.283, waits
    assert max(waits[:-1]) < 100, waits
    print("PASS 513 ms event fires once inside the stall")

    _, overdue, answered = replay("transport-event.txt")
    assert overdue == [], overdue
    assert max(1000 * (done - start) for start, done in answered) < 30, answered
    print("PASS 7 ms reply lost in transport does not fire")


if __name__ == "__main__":
    main()
