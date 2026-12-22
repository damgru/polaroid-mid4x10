"""Read per-thread audio scheduling counters from a stopped ARM QEMU guest."""
import json
import os
from pathlib import Path
import re
import struct
import subprocess

from check_stock import require


# This reader is specific to the single-CPU software HAL test kernel.
# Verify every offset against the exact unstripped vmlinux before use.
LAYOUT = {
    "task_struct": dict(__state=504, on_rq=529, prio=564, se=640, sched_info=1512,
                        tasks=1576, pid=1704, tgid=1708, thread_node=1796,
                        nvcsw=1872, nivcsw=1876, comm=2004, signal=2040),
    "sched_entity": dict(sum_exec_runtime=88),
    "sched_info": dict(run_delay=8),
    "signal_struct": dict(thread_head=16),
    "tk_data": dict(seq=0, timekeeper=8),
    "timekeeper": dict(tkr_mono=0, xtime_sec=56),
    "tk_read_base": dict(shift=28, xtime_nsec=32),
}


def check_layout(raw):
    for name, fields in LAYOUT.items():
        blocks = re.findall(r"^\[\d+\] STRUCT '" + name + r"' [^\n]*\n((?:\t[^\n]*\n)+)", raw, re.M)
        require(len(blocks) == 1, "missing or ambiguous BTF structure " + name)
        for key, offset in fields.items():
            matches = re.findall(r"^\t'" + key + r"' type_id=\d+ bits_offset=(\d+)$", blocks[0], re.M)
            require(matches == [str(offset * 8)], "unexpected offset for " + name + "." + key)


def validate_kernel(path):
    with path.open("rb") as stream:
        header = stream.read(20)
    require(header[:6] == b"\x7fELF\x01\x01" and header[18:20] == b"\x28\0", "expected ARM ELF32")
    check_layout(subprocess.check_output(["bpftool", "btf", "dump", "file", path, "format", "raw"], text=True))


def word(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def wide(data, offset):
    return struct.unpack_from("<Q", data, offset)[0]


def wall_ns(data):
    # A debugger stop may catch the guest updating its timekeeper.
    if word(data, 0) & 1:
        return None
    shift = word(data, 8 + 28)
    require(shift < 64, "invalid clock shift")
    ns = wide(data, 8 + 32) >> shift
    require(ns < 10**9, "invalid wall clock fraction")
    return wide(data, 8 + 56) * 10**9 + ns


def pointer(address):
    require(0xc0000000 <= address < 0xfffff000 and address % 4 == 0, "invalid guest list pointer")
    return address


def members(read, head, offset, limit):
    node = word(read(pointer(head), 4), 0)
    seen = set()
    while node != head:
        require(node not in seen and len(seen) < limit, "invalid guest list cycle")
        seen.add(node)
        yield pointer(node - offset)
        node = word(read(pointer(node), 4), 0)


def find_server(read, init):
    for task in members(read, init + 1576, 1576, 512):
        if read(task + 2004, 12) == b"audioserver\0":
            return task
    return None


def sample(read, leader, clock):
    now = wall_ns(read(clock, 72))
    if now is None:
        return None
    pid = word(read(leader + 1704, 4), 0)
    require(pid > 1 and read(leader + 2004, 12) == b"audioserver\0", "audio process changed")
    signal = pointer(word(read(leader + 2040, 4), 0))
    threads = {}
    for task in members(read, signal + 16, 1796, 128):
        first = read(task + 504, 232)
        last = read(task + 1512, 368)
        tid = word(last, 192)
        require(tid and tid not in threads and word(last, 196) == pid, "invalid audio thread group")
        threads[tid] = dict(state=word(first, 0), queued=first[25], priority=word(first, 60),
                            cpu_ns=wide(first, 224), delay_ns=wide(last, 8),
                            voluntary=word(last, 360), involuntary=word(last, 364))
    require(pid in threads, "missing audio leader")
    return dict(wall_ns=now, pid=pid, threads=threads)


class AudioTrace:
    """One trace per disposable VM. Never save task addresses or raw memory."""

    def __init__(self, kernel, path):
        validate_kernel(kernel)
        require(not path.resolve().is_relative_to(Path(__file__).resolve().parents[1]),
                "choose a private trace outside this checkout")
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        self.stream = os.fdopen(fd, "w")
        self.leader = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stream.close()

    def record(self, read, syms):
        if self.leader is None:
            self.leader = find_server(read, syms["init_task"])
        if self.leader is None:
            return
        if read(self.leader + 2004, 12) != b"audioserver\0":
            self.leader = None
            return
        row = sample(read, self.leader, syms["timekeeper_data"])
        if row:
            print(json.dumps(row, separators=(",", ":")), file=self.stream, flush=True)
