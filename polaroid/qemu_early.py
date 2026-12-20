#!/usr/bin/env python3
"""Exercise ARM early initrd reservation and XBC parsing with the board DTB, before IRQ init."""
import argparse
from functools import partial
from pathlib import Path
import struct
import subprocess
import tempfile

from check_appended import symbols
from check_boot_memory import RAM, check_build
from check_stock import read_local, require
from qemu_external import ENTRY, modeled_layout
from qemu_handoff import IMAGE, request, run
from ram.build import archive
from sd_boot import board_tree, sd_bootconfig

UID = "01234567-89ab-cdef-0123-456789abcdef"
# Negative control only: model a stale initrd argument surviving firmware fixups.
STALE = (ENTRY, 8 << 20)


def observe(sock, syms, base, blob, stale):
    def read(address, size):
        data = bytes.fromhex(request(sock, f"m{address:x},{size:x}").decode())
        require(len(data) == size, "short kernel memory read")
        return data

    def word(key):
        return struct.unpack("<I", read(syms[key], 4))[0]

    def stop(address):
        require(request(sock, f"Z1,{address:x},4") == b"OK", "cannot set breakpoint")
        require(request(sock, "c").startswith((b"T05", b"S05")), "missing stop")
        regs = struct.unpack_from("<16I", bytes.fromhex(request(sock, "g").decode()))
        require(regs[15] == address, f"unexpected stop at {regs[15]:#x}")
        require(request(sock, f"z1,{address:x},4") == b"OK", "cannot clear breakpoint")
        return regs[14]  # LR at function entry

    def physical():
        return word("phys_initrd_start"), word("phys_initrd_size")

    require(request(sock, f"z1,{IMAGE:x},4") == b"OK", "cannot resume past Image")
    require(request(sock, f"Z1,{syms['init_IRQ']:x},4") == b"OK", "cannot guard IRQ init")
    for key in ("__mmap_switched", "setup_arch", "setup_machine_fdt", "parse_early_param"):
        stop(syms[key])
    require(physical() == (base, len(blob)), "ARM did not import the FDT initrd")
    ret = stop(syms["reserve_initrd_mem"])
    start, size = STALE if stale else (base, len(blob))
    require(physical() == (start, size), "unexpected early parameter precedence")
    stop(ret)
    begin = start - RAM + 0xc0000000
    require((word("initrd_start"), word("initrd_end")) == (begin, begin + size),
            "unexpected virtual initrd reservation")
    ret = stop(syms["setup_boot_config"])
    stop(ret)
    nodes = word("xbc_node_num")
    length = word("xbc_data_size")
    if stale:
        require(nodes == length == 0 and word("initrd_end") == begin + size,
                "unexpected XBC from stale address")
    else:
        raw, = struct.unpack_from("<I", blob, len(blob) - 20)
        require(nodes == 5 and 0 < length <= raw and word("initrd_end") == begin + size - 20 - raw,
                "XBC not parsed or trailer not trimmed")
        data = read(word("xbc_data"), length)
        require(b"mid4x10\0" in data and UID.encode() + b"\0" in data, "missing XBC values")
    print(f"FDT initrd={base:#x}, reserved={start:#x}+{size}, XBC nodes={nodes}, bytes={length}")


def early(build):
    kernel, _ = check_build(build)
    require({"CONFIG_BOOT_CONFIG_FORCE=y", "CONFIG_ARCH_ROCKCHIP=y",
             "CONFIG_BLK_DEV_INITRD=y", "# CONFIG_THUMB2_KERNEL is not set"}
            <= set((build / ".config").read_text().splitlines()), "unsupported hardware build")
    syms = symbols(build / "vmlinux")
    image = read_local(build / "arch/arm/boot/Image", 0x2000000)
    # A gzip CPIO plus zero padding and synthetic XBC. No userspace is ever run.
    blob = sd_bootconfig(archive(b"unused").ljust(1260000, b"\0"), UID)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sd.dtb"
        _, args = board_tree(build / "rk3126-midb147pce51-sd.dtb", path, UID)
        args = " ".join(x for x in args.split() if not x.startswith("androidboot."))
        for move, stale in ((False, False), (True, False), (False, True)):
            r2, base = modeled_layout(move=move, ramdisk_size=len(blob))
            extra = " initrd=0x%x,0x%x" % STALE if stale else ""
            subprocess.run(["fdtput", "-ts", path, "/chosen", "bootargs", args + extra], check=True)
            for key, value in (("start", base), ("end", base + len(blob))):
                subprocess.run(["fdtput", "-tu", path, "/chosen", "linux,initrd-" + key,
                                str(value)], check=True)
            tree = path.read_bytes()
            require((r2, base) == modeled_layout(move=move, tree_size=len(tree),
                                                ramdisk_size=len(blob)), "unstable memory model")
            run(ENTRY, kernel, r2, image, tree, external_ramdisk=(base, blob),
                after_image=partial(observe, syms=syms, base=base, blob=blob, stale=stale))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    early(parser.parse_args().build)
    print("Stopped after setup_boot_config. No physical firmware, IRQ init or userspace tested.")
