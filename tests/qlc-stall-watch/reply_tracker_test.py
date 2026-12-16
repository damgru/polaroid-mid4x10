#!/usr/bin/env python3
"""Control frames, coalesced replies and resets in the reply tracker."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tools/qlc-stall-watch"))

from reply_tracker import ReplyTracker  # noqa: E402
from segment import Segment  # noqa: E402

DESK = "192.168.1.71.45040"
MASTER = "192.168.1.76.9998"


def to_master(time, length, flags="P."):
    return Segment(time, DESK, MASTER, flags, length)


def to_desk(time, length, flags="P."):
    return Segment(time, MASTER, DESK, flags, length)


def main():
    tracker = ReplyTracker(9998)
    tracker.observe(to_master(0.0, 6))
    assert tracker.overdue(1.0, 0.3) is None, "a Pong is not a request"
    tracker.observe(to_master(0.0, 29))
    tracker.observe(to_master(0.4, 29))
    assert tracker.observe(to_desk(0.5, 2)) is None, "a Ping is not a reply"
    assert tracker.observe(to_desk(0.5, 0, ".")) is None, "an ACK is not a reply"
    assert tracker.overdue(0.299, 0.3) is None
    assert tracker.overdue(0.3, 0.3) == (DESK, 0.0), "the oldest request is reported"
    assert tracker.overdue(0.9, 0.3) is None, "each request is reported once"
    assert tracker.observe(to_desk(1.0, 62)) == (DESK, 0.0), "one segment answers both"
    assert tracker.overdue(5.0, 0.3) is None
    tracker.observe(to_master(6.0, 29))
    assert tracker.observe(to_master(6.1, 0, "R")) is None
    assert tracker.overdue(9.0, 0.3) is None, "a reset forgets the request"
    tracker.observe(to_master(10.0, 29))
    assert tracker.overdue(10.3, 0.3) == (DESK, 10.0), "a new request is reported again"
    for flags in ("F.", "S"):
        tracker.observe(to_master(20.0, 29))
        assert tracker.observe(to_desk(20.1, 0, flags)) is None
        assert tracker.overdue(30.0, 0.3) is None, f"{flags} ends the connection"
    tracker.observe(to_master(40.0, 29))
    assert tracker.observe(to_desk(40.1, 62, "FP.")) == (DESK, 40.0), "a closing segment can carry the reply"
    tracker.observe(to_master(50.0, 29))
    tracker.observe(to_master(50.1, 0, "F."))
    assert tracker.overdue(50.4, 0.3) == (DESK, 50.0), "the master can still answer a desk that closed its side"
    print("PASS reply tracker")


if __name__ == "__main__":
    main()
