#!/usr/bin/env python3
"""Check conditional ARM Linux 7.3.9 handoff collisions on MIDB147PCE51."""
import argparse
from pathlib import Path
import struct
import subprocess
import zlib

from check_stock import BLOCK, BOOT, inspect, read_local, require

RAM = 0x60000000
ENTRY = 0x60408000
TAGS = 0x60088000
RESOURCE_DTB = 0x60F00000 + 3 * BLOCK
INITRD = 0x62000000


def spans(image_size, bss_size, symbols, stack):
    # arch/arm/boot/compressed/head.S. With the stock entry above the
    # output start, cache_on is not skipped and the low bit of r4 is zero.
    start = (ENTRY & 0xF8000000) + 0x8000
    end = start + image_size
    require(0 < image_size and 0 < bss_size and
            0 < symbols["restart"] < symbols["wont_overwrite"] <
            symbols["reloc_code_end"] < symbols["_edata"] < stack,
            "unexpected ARM decompressor geometry")
    regions = {
        "page tables": (start - 16384, start),
        "Image": (start, end),
        "BSS": (end, end + bss_size),
        "original zImage and initial stack": (ENTRY, ENTRY + stack),
    }
    # restart copies itself forward past the inflated Image, in 32-byte
    # blocks. The relocated stack and 64 KiB heap move by the same delta.
    base = ENTRY
    if end > ENTRY + symbols["wont_overwrite"]:
        begin = symbols["restart"] & ~31
        pad = (symbols["reloc_code_end"] - symbols["restart"] + 256) & ~255
        destination = (end + pad) & ~255
        base = destination - begin
        regions["relocated decompressor"] = (destination, base + stack)
    regions["decompression heap"] = (base + stack, base + stack + 65536)
    for name, (lo, hi) in regions.items():
        require(RAM <= lo < hi, f"invalid {name} span")
    name, (_, limit) = max(regions.items(), key=lambda item: item[1][1])
    require(limit <= INITRD,
            f"{name} ends at {limit:#x}, {limit - INITRD} bytes beyond "
            f"the assumed initramfs start {INITRD:#x}")
    return regions


def check_build(build):
    boot = build / "arch/arm/boot"
    require((build / "include/config/kernel.release").read_text().strip() == "7.3.9",
            "expected Linux 7.3.9")
    settings = set((build / ".config").read_text().splitlines())
    require({"CONFIG_AUTO_ZRELADDR=y", "CONFIG_ARM_PATCH_PHYS_VIRT=y", "CONFIG_KERNEL_GZIP=y",
             "CONFIG_PAGE_OFFSET=0xC0000000", "# CONFIG_ARM_LPAE is not set",
             "# CONFIG_ARM_APPENDED_DTB is not set"} <= settings and
            not settings.intersection({"CONFIG_ZBOOT_ROM=y", "CONFIG_XIP_KERNEL=y"}),
            "unsupported kernel configuration")
    z = read_local(boot / "zImage", BOOT)
    image = read_local(boot / "Image", INITRD - RAM)
    symbols = {}
    listing = subprocess.check_output(["nm", boot / "compressed/vmlinux"], text=True)
    for line in listing.splitlines():
        fields = line.split()
        if len(fields) == 3:
            symbols[fields[2]] = int(fields[0], 16)
    require(len(z) >= 60 and struct.unpack_from("<III", z, 36) == (0x016F2818, 0, len(z))
            and symbols["_start"] == 0 and symbols["_edata"] == len(z),
            "mismatched ARM zImage")
    table, = struct.unpack_from("<I", z, 56)
    count, magic, size_ptr, bss, offset, heap, last = struct.unpack_from("<7I", z, table)
    require((count, magic, offset, heap, last) == (6, 0x5A534C4B, 0x8000, 65536, 0)
            and table == symbols["_table_start"] and bss == symbols["_kernel_bss_size"]
            and size_ptr == symbols["input_data_end"] - 4, "unexpected zImage size table")
    size, = struct.unpack_from("<I", z, size_ptr)
    stream = zlib.decompressobj(31)
    require(size == len(image) and stream.decompress(z[symbols["input_data"]:size_ptr + 4],
                                                    size + 1) == image and stream.eof
            and not stream.unused_data, "Image differs from compressed payload")
    lc = symbols["LC1"]
    stack, data_end = struct.unpack_from("<II", z, lc)
    require(data_end + lc == len(z) and stack + lc == symbols["_end"] + 4096,
            "unexpected first-stage stack")
    return z, spans(size, bss, symbols, stack + lc)


def collisions(regions, address, length):
    require(address % 8 == 0 and length > 0 and RAM <= address < address + length <= RAM + 0x20000000,
            "expected aligned DTB in lower 512 MiB")
    return [name for name, (lo, hi) in regions.items() if address < hi and lo < address + length]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("dtb", type=Path, nargs="?", help="exact compiled Polaroid tree, not the QEMU virt tree")
    parser.add_argument("--image", type=Path, help="optional matching private Android boot slot")
    parser.add_argument("--r2", type=lambda s: int(s, 0), help="test one hypothetical external DTB address")
    parser.add_argument("--bounds-only", action="store_true", help="check the decompression workspace only")
    args = parser.parse_args()
    if args.bounds_only:
        if args.dtb or args.image or args.r2 is not None:
            parser.error("--bounds-only takes only the build directory")
    elif not args.dtb:
        parser.error("provide a DTB for the handoff check or select --bounds-only")
    try:
        kernel, regions = check_build(args.build)
        if args.bounds_only:
            margin = INITRD - max(end for _, end in regions.values())
            print(f"ARM decompression margin before assumed initramfs: {margin} bytes. DTB placement unchecked.")
            return 0
        tree = read_local(args.dtb, BOOT)
        compatible = subprocess.check_output(["fdtget", "-ts", args.dtb, "/", "compatible"])
        require(compatible.strip() == b"polaroid,midb147pce51 rockchip,rk3126", "wrong board")

        def cells(node):
            out = subprocess.check_output(["fdtget", "-tx", args.dtb, node, "reg"])
            return tuple(int(word, 16) for word in out.split())

        require(cells("/memory@60000000") in ((RAM, 0x20000000), (RAM, 0x40000000))
                and cells("/cpus/cpu@f00") == (0xF00,), "unexpected RAM or CPU0")
        # Without a packed image conservatively cover a whole boot slot.
        ramdisk = BOOT
        if args.image:
            embedded, _, ramdisk, _ = inspect(read_local(args.image, BOOT), BOOT, tree)
            require(embedded == kernel, "packed kernel differs from build")
        regions["initramfs" if args.image else "possible initramfs"] = (INITRD, INITRD + ramdisk)
        for label, (lo, hi) in regions.items():
            print(f"{label}: [0x{lo:08x}, 0x{hi:08x})")
        print("Hypotheses only. Actual r2, fixups, firmware reservations and hardware boot unverified.")
        failure = False
        for address in (TAGS, RESOURCE_DTB) if args.r2 is None else (args.r2,):
            hits = collisions(regions, address, len(tree))
            print(f"r2=0x{address:08x}: " + (", ".join(hits) if hits else "no modeled overlap"))
            failure |= bool(hits)
        return int(failure)
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError, zlib.error, struct.error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
