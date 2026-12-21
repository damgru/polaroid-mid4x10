"""Check Android's GenericInstrumentation loader in one private QEMU console log."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require

SUCCESS = "PASS Android pinned two GenericInstrumentation maps and seven programs before Zygote and SurfaceFlinger"
OBJECT = b"/apex/com.android.uprobestats/etc/bpf/uprobestats/GenericInstrumentation.o"
LOADING = b"UprobeStatsBpfLoad loading optional ELF object " + OBJECT + b" with license GPL"
MAPS = {b"call_detail_buf", b"call_timestamp_buf"}
PROGRAMS = {b"uprobe_call_detail", b"uprobe_call_timestamp"} | {
    f"uprobe_call_timestamp_{i}".encode() for i in range(1, 6)}
PIN = re.compile(rb"(map|prog) /sys/fs/bpf/uprobestats/\1_GenericInstrumentation_(\w+) id ([1-9]\d*)")


def check(log):
    lines = log.splitlines()

    def once(pattern):
        found = [(i, match) for i, line in enumerate(lines) if (match := re.search(pattern, line))]
        require(len(found) == 1, "expected one Android loader run and service startup")
        return found[0]

    start, match = once(rb"init: \.\.\. started service 'bpfloader' has pid ([1-9]\d*)$")
    end, _ = once(rb"init: Service 'bpfloader' \(pid " + match[1] + rb"\) exited with status 0\b")
    zygote, _ = once(rb"init: \.\.\. started service 'zygote' has pid [1-9]\d*$")
    display, _ = once(rb"init: \.\.\. started service 'surfaceflinger' has pid [1-9]\d*$")
    require(start < end < min(zygote, display), "unexpected Android service order")
    seen = {b"map": {}, b"prog": {}}
    active = loaded = False
    for i, line in enumerate(lines):
        _, tag, msg = line.partition(b"UprobeStatsBpfLoad: ")
        if not tag:
            continue
        if msg == LOADING:
            require(not loaded and start < i < end, "repeated or misplaced generic object")
            active = loaded = True
        elif b"loading optional ELF object " in msg:
            active = False
        elif b"GenericInstrumentation" in msg:
            pin = PIN.fullmatch(msg)
            require(active and i < end and pin, "unexpected generic loader message")
            kind, name, ident = pin.groups()
            require(name not in seen[kind] and ident not in seen[kind].values(), "duplicate generic pin")
            seen[kind][name] = ident
        elif active:
            require(b"failed" not in msg.lower(), "generic program load failed")
    require(seen[b"map"].keys() == MAPS and seen[b"prog"].keys() == PROGRAMS,
            "incomplete generic pin set")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    args = parser.parse_args()
    check(read_local(args.console, 128 << 20))
    print(SUCCESS)
