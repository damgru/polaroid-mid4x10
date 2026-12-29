"""Measure Linux host scheduling gaps for the QEMU main thread only."""
from pathlib import Path
import re
import time


# Linux emits separate messages for ordinary and expedited grace periods.
RCU_STALL = re.compile(rb"rcu: .*?(?:detected (?:expedited )?stall|timer wakeup didn't happen|kthread starved)")


class MainLoop:
    def __init__(self):
        self.counter = None
        self.since = None
        self.longest = 0.0
        self.samples = 0

    def observe(self, pid):
        # /proc/PID/schedstat is per-task. A busy vCPU must not mask a
        # sleeping main thread. This is passive and never wakes the VM.
        raw = Path(f"/proc/{pid}/schedstat").read_text()
        self.sample(time.monotonic(), int(raw.split()[0]))

    def sample(self, now, counter):
        if counter <= 0 or (self.counter is not None and counter < self.counter):
            raise ValueError("Missing or reset host scheduling counter")
        if counter != self.counter:
            self.since = now
            self.counter = counter
        self.samples += 1
        self.longest = max(self.longest, now - self.since)

    def verify(self, log):
        if self.samples < 2:
            raise ValueError("Missing QEMU main thread samples")
        print(f"QEMU main thread: {self.samples} samples, longest unchanged interval {self.longest:.2f} s")
        if RCU_STALL.search(log):
            raise ValueError("RCU stall in observed guest")
        if self.longest >= 3:
            raise ValueError("QEMU main thread unscheduled for at least 3 s")
