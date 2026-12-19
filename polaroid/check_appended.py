#!/usr/bin/env python3
"""Offline check of the appended-tree RK3126 RAM probe. No boot image or device access."""
import argparse
from pathlib import Path
import struct
import subprocess
import zlib

from check_stock import BOOT, read_local, require


def symbols(path):
    return {col[2]: int(col[0], 16) for line in subprocess.check_output(
        ["nm", path], text=True).splitlines() if len(col := line.split()) == 3}


def handoff(entry, payload, syms, length):
    """Model the ARM 7.3.9 restart copy in memory, including appended DTB and 32-byte tail."""
    start = (entry & 0xF8000000) + 0x8000
    require(start == 0x60008000 and entry > start and entry % 32 == 0, "unexpected entry")
    data = syms["_edata"]
    magic, total = struct.unpack_from(">II", payload, data)
    require(magic == 0xD00DFEED and 40 <= total and data % 8 == 0, "missing or unaligned DTB")
    padded = (total + 7) & ~7
    require(len(payload) == (data + padded + 31) & ~31, "truncated DTB or wrong tail")
    bss = syms["_kernel_bss_size"]
    size = length + max(0, bss - (data - syms["wont_overwrite"]))
    base = entry
    if start + size > entry + syms["wont_overwrite"]:
        begin = syms["restart"] & ~31
        pad = (syms["reloc_code_end"] - syms["restart"] + 256) & ~255
        destination = (start + size + pad) & ~255
        base = destination - begin
        require(destination > entry + begin, "invalid backward copy")
        body = bytearray(len(payload) + base - entry)
        body[:len(payload)] = payload
        for offset in range(len(payload) - 32, begin - 1, -32):
            pos = base - entry + offset
            body[pos:pos + 32] = body[offset:offset + 32]
        require(body[base-entry+begin:] == payload[begin:], "restart copy mismatch")
        require(start + size <= base + syms["wont_overwrite"], "restart would relocate again")
    r2 = base + data
    heap_end = base + syms["_end"] + padded + 4096 + 65536
    require(start + length + bss <= r2 and r2 + total < heap_end <= 0x80000000,
            "DTB collision or workspace outside lower 512 MiB")
    print(f"entry={entry:#x} restart_delta={base-entry:#x} r2={r2:#x} "
          f"DTB_end={r2+total:#x} heap_end={heap_end:#x}")
    return r2


def check(build, archive, tree):
    boot = build / "arch/arm/boot"
    require((build / "include/config/kernel.release").read_text().strip() == "7.3.9",
            "expected Linux 7.3.9")
    cfg = set((build / ".config").read_text().splitlines())
    require({"CONFIG_ARM_APPENDED_DTB=y", "# CONFIG_ARM_ATAG_DTB_COMPAT is not set",
             "CONFIG_AUTO_ZRELADDR=y", "CONFIG_KERNEL_GZIP=y", "CONFIG_INITRAMFS_COMPRESSION_NONE=y",
             "CONFIG_USB_G_SERIAL=y", "CONFIG_DEVTMPFS=y", "CONFIG_USB_DWC2_PERIPHERAL=y",
             "CONFIG_ANDROID_BINDERFS=y"} <= cfg and
            not cfg.intersection({"CONFIG_BLOCK=y", "CONFIG_MMC=y", "CONFIG_SMP=y"}),
            "expected dedicated single-core appended RAM probe")
    z = read_local(boot / "zImage", BOOT)
    image = read_local(boot / "Image", 0x2000000)
    syms = symbols(boot / "compressed/vmlinux")
    require(struct.unpack_from("<III", z, 36) == (0x016F2818, 0, len(z)) and
            syms["_edata"] == len(z), "unexpected ARM zImage geometry")
    require(struct.pack("<I", 0xE1A08006) in z[syms["restart"]:syms["wont_overwrite"]]
            and struct.unpack_from("<4I", z, syms["__enter_kernel"]) ==
            (0xE3A00000, 0xE1A01007, 0xE1A02008, 0xE1A0F004), "unexpected register handoff")
    stream = zlib.decompressobj(31)
    require(stream.decompress(z[syms["input_data"]:syms["input_data_end"]], len(image)+1) == image
            and stream.eof and not stream.unused_data, "compressed Image mismatch")
    kernel = symbols(build / "vmlinux")
    start = kernel["__initramfs_start"] - kernel["_text"]
    size, = struct.unpack_from("<I", image, kernel["__initramfs_size"] - kernel["_text"])
    require(size == len(archive) and image[start:start+size] == archive
            and b"init\0" in archive and b"MIDB147PCE51: PID1 and Binder 8 x3 OK" in archive,
            "embedded PID 1 archive mismatch")
    require(kernel["__bss_stop"] - kernel["_text"] == len(image) + syms["_kernel_bss_size"],
            "unexpected BSS")
    require(tree == read_local(build / "rk3126-midb147pce51-probe.dtb", BOOT)
            and struct.unpack_from(">I", tree, 4)[0] == len(tree),
            "different or partial board tree")
    payload = z + tree + bytes(-(len(z) + len(tree)) % 32)
    print(f"zImage={len(z)} tree={len(tree)} combined={len(payload)} built-in initramfs={size}")
    for entry in (0x60408000, 0x62000000):
        handoff(entry, payload, syms, len(image))
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("tree", type=Path)
    args = parser.parse_args()
    check(args.build, read_local(args.archive, BOOT), read_local(args.tree, BOOT))
    print("Static address model only. No firmware handoff or physical boot verified.")
