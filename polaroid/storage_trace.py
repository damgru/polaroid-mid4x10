"""Report only relative times and event names from an SD guest storage trace."""
import argparse
from pathlib import Path
import re


LINE = re.compile(rb" *([0-9]+)\.([0-9]{3}) +[0-9]+ +[0-9]+ [IEW] (\w+) *: (.*)")
EVENTS = (
    (b"StorageSessionController", rb"Creating and starting session with id: emulated;0", "request"),
    (b"StorageUserConnection", rb"Binding to the ExternalStorageService for user 0", "bind"),
    (b"StorageUserConnection", rb"Bound to the ExternalStorageService for user 0", "bound"),
    (b"StorageUserConnection", rb"Service: \[.*ExternalStorageServiceImpl\}\] connected\. User \[0\]", "connected"),
    (b"ExternalStorageServiceImpl", rb"Starting session for id: emulated;0", "start"),
    (b"FuseDaemonThread", rb"Starting thread for emulated;0 \.\.\.", "fuse"),
    (b"StorageSessionController", rb"Notifying volume state changed for session with id: emulated;0", "notify"),
    (b"StorageManagerService", rb"Failed to mount volume VolumeInfo\{emulated;0\}:?", "mount-failed"),
    (b"StorageManagerService", rb"Failed to notify volume state changed to the Storage Service", "notify-failed"),
)


def timeline(console):
    events = []
    for line in console.splitlines():
        record = LINE.fullmatch(line)
        if not record:
            continue
        seconds, millis, tag, message = record.groups()
        for source, pattern, name in EVENTS:
            if source == tag and re.fullmatch(pattern, message):
                events.append((int(seconds) * 1000 + int(millis), name))
                break
    if not events or events[0][1] != "request":
        raise ValueError("missing initial emulated storage request")
    start = events[0][0]
    if any(b[0] < a[0] for a, b in zip(events, events[1:])):
        raise ValueError("out-of-order storage timestamps")
    return [(time - start, event) for time, event in events]


def report(console):
    for elapsed, event in timeline(console):
        print(f"SD storage +{elapsed} ms {event}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    report(parser.parse_args().console.read_bytes())
