#!/usr/bin/env python3
"""Compare kernel unmap or anonymous page discard times in two diskless four-core QEMU guests."""
import argparse
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import tempfile

from check_stock import require
from ram.loop_watch import RCU_STALL

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "kernel/tlb-test"
IMAGE = "arch/arm/boot/zImage"
MARKER = b"MID4X10 QEMU kernel TLB range limit enabled"
USER_MARKER = b"MID4X10 QEMU user TLB range limit enabled"


def samples(log, trial, *, heap=False):
    require(log.count(b"Linux version ") == 1 and
            log.count(b"smp: Brought up 1 node, 4 CPUs") == 1 and
            log.count(MARKER) == int(heap or trial) and
            log.count(USER_MARKER) == int(heap and trial), "wrong kernel or CPU profile")
    require(not RCU_STALL.search(log) and not re.search(
        rb"Kernel panic|BUG:|WARNING: CPU:|Oops:|MID4X10-(?:unmap|heap-test) FAIL", log), "guest failure")
    tag = b"MID4X10-heap-test" if heap else b"MID4X10-unmap"
    prefix = rb"^" if heap else rb"^\[ *[0-9.]+\] "
    events = list(re.finditer(prefix + tag + rb" run=(\d+) pages=(\d+) "
                              rb"checked=4 us=([1-9]\d*)\r?\n", log, re.M))
    require([(int(m[1]), int(m[2])) for m in events] == list(enumerate((64, 1024, 1024, 1024))),
            "incomplete or reordered unmap sequence")
    passed = re.search(rb"^" + tag + rb" PASS\r?\n", log, re.M)
    require(log.count(tag) == 5 and passed and
            events[-1].end() <= passed.start() < log.find(b"reboot: Restarting system"),
            "missing final guest result")
    return [int(m[3]) for m in events]


def build_module(work, trial):
    shutil.copyfile(SOURCE / "probe.c", work / "probe.c")
    (work / "Makefile").write_text("obj-m := probe.o\n")
    subprocess.run(["make", "-s", "-C", (trial / "source").resolve(strict=True),
                    f"O={trial}", "ARCH=arm", "LLVM=1", f"M={work}", "modules"], check=True)


def prepare(work, trial, *, heap=False, sysroot=None):
    cc = os.environ.get("CROSS_COMPILE", "arm-linux-gnueabihf-") + "gcc"
    flags = ["-static", "-Wall", "-Wextra", "-Werror"]
    manifest = "dir /dev 755 0 0\nnod /dev/console 600 0 0 c 5 1\nfile /init init 755 0 0\n"
    if heap:
        flags.extend(["-O2", "-pthread", SOURCE / "heap.c"])
        if sysroot:
            flags.append(f"--sysroot={sysroot}")
    else:
        build_module(work, trial)
        flags.extend(["-nostdlib", "-ffreestanding", "-marm", "-Os", "-fomit-frame-pointer",
                      "-I", ROOT / "ram", SOURCE / "init.c"])
        manifest += "file /probe.ko probe.ko 600 0 0\n"
    subprocess.run([cc, *flags, "-o", work / "init"], check=True)
    (work / "manifest").write_text(manifest)
    with (work / "probe.cpio").open("wb") as target:
        subprocess.run([trial / "usr/gen_init_cpio", "manifest"], cwd=work, stdout=target, check=True)


def compare(control, trial, qemu, *, heap=False, sysroot=None):
    for name in (".config", "include/config/kernel.release"):
        require((control / name).read_bytes() == (trial / name).read_bytes(), "kernel builds differ in " + name)
    require((control / IMAGE).read_bytes() != (trial / IMAGE).read_bytes(), "identical kernel images")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        prepare(work, trial, heap=heap, sysroot=sysroot)
        args = ["-cpu", "cortex-a7", "-smp", "4", "-m", "1024", "-no-reboot", "-nodefaults",
                "-display", "none", "-nic", "none", "-serial", "stdio", "-initrd", "probe.cpio",
                "-append", "console=ttyAMA0 rdinit=/init panic=1"]
        subprocess.run([qemu, "-M", "virt,dumpdtb=virt.dtb", *args, "-kernel", trial / IMAGE],
                       cwd=work, timeout=30, check=True)
        subprocess.run(["fdtput", "-ts", "virt.dtb", "/", "compatible", "polaroid,midb147pce51",
                        "rockchip,rk3126", "linux,dummy-virt"], cwd=work, check=True)
        times = {"control": [], "trial": []}
        for index in (0, 1, 1, 0, 0, 1):
            kernel = (control, trial)[index]
            label = ("control", "trial")[index]
            proc = subprocess.run([qemu, "-M", "virt", *args, "-kernel", kernel / IMAGE, "-dtb", "virt.dtb"],
                                  cwd=work, check=True, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=120)
            small, *large = samples(proc.stdout, bool(index), heap=heap)
            times[label].extend(large)
            print(f"{label} guest us 64 pages={small} 1024 pages={large}", flush=True)
        for label, values in times.items():
            print(f"{label} 1024 pages n={len(values)} median_us={median(values)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("trial", type=Path)
    parser.add_argument("--qemu", default="qemu-system-arm", type=Path)
    parser.add_argument("--heap", action="store_true", help="compare kernel-only and kernel plus user TLB patches")
    parser.add_argument("--sysroot", type=Path, help="ARM libc sysroot for the heap test")
    args = parser.parse_args()
    if args.sysroot and not args.heap:
        parser.error("--sysroot needs --heap")
    compare(args.control.resolve(), args.trial.resolve(), shutil.which(args.qemu) or args.qemu.resolve(),
            heap=args.heap, sysroot=args.sysroot)
