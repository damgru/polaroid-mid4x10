"""Verify the Android 17 debuggable guest attached both wakeup-source probes."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require


ATTACH = b"Successfully attached and pinned program tracepoint_power_wakeup_source_"
EXPECTED = [
    b"Loading /system/etc/bpf/kernelWakelockDuration.bpf",
    ATTACH + b"activate",
    ATTACH + b"deactivate",
    b"Loading system/etc/bpf/kernelWakelockDurationTest.bpf",
    b"Loading legacy BPF progs",
]


def check(log):
    events = []
    loader = set()
    initialized = 0
    for line in log.splitlines():
        if b"Cannot open the KernelWakelockDuration eBPF map" in line:
            raise ValueError("Suspend service could not open the map")
        if line.endswith(b"I android.system.suspend-service: KernelWakelockDuration initialized"):
            require(ATTACH + b"deactivate" in events, "Initialization before attachment")
            initialized += 1
        if b"BpfLoader-rs:" not in line:
            continue
        if b"kernelWakelockDuration" in line and b": Loading " not in line:
            raise ValueError("Wakelock object load incomplete or failed")
        match = re.search(rb"\s([0-9]+)\s+[0-9]+ I BpfLoader-rs: (.+)$", line)
        if match and match[2] in EXPECTED:
            loader.add(match[1])
            events.append(match[2])
    require(len(loader) == 1 and events == EXPECTED, "Missing or mixed wakelock loader events")
    require(initialized == 1, "Missing or repeated suspend service initialization")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logcat", type=Path)
    check(read_local(parser.parse_args().logcat, 32 << 20))
    print("Both wakeup-source programs attached and the suspend service opened the map")
