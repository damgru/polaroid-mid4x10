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


CPU = b"Loading /system/etc/bpf/cputimeinstate/timeInState.bpf"
DMA = b"Loading /system/etc/bpf/dmabuf/dmabufIter.bpf"
ITERATOR = b"Successfully attached and pinned program iter_dmabuf"


def check(log, *, accounting=False):
    expected = [CPU, *EXPECTED[:-1], DMA, ITERATOR, EXPECTED[-1]] if accounting else EXPECTED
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
        if accounting and any(name in line for name in (b"timeInState.bpf", b"dmabufIter.bpf")):
            require(line.endswith((b": " + CPU, b": " + DMA)), "CPU or DMA-BUF object load failed")
        match = re.search(rb"\s([0-9]+)\s+[0-9]+ I BpfLoader-rs: (.+)$", line)
        if match and match[2] in expected:
            loader.add(match[1])
            events.append(match[2])
    require(len(loader) == 1 and events == expected, "Missing or mixed wakelock loader events")
    require(initialized == 1, "Missing or repeated suspend service initialization")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logcat", type=Path)
    parser.add_argument("--accounting", action="store_true", help="also check CPU and DMA-BUF loader messages")
    args = parser.parse_args()
    check(read_local(args.logcat, 32 << 20), accounting=args.accounting)
    if args.accounting:
        print("No reported timeInState load error and DMA-BUF iterator attached")
    print("Both wakeup-source programs attached and the suspend service opened the map")
