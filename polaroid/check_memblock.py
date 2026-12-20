"""Compare stock debugfs memblock ranges with the modeled boot layout, offline."""
import argparse
from pathlib import Path
import re
import sys

from check_stock import BOOT, inspect, read_local, require
from check_fdt_relocation import load, relocate


def ranges(text):
    result = []
    for line in text.splitlines():
        match = re.fullmatch(r"\s*(\d+): (0x[\da-fA-F]+)\.\.(0x[\da-fA-F]+)\s*", line)
        require(match and int(match[1]) == len(result), "invalid memblock row or index")
        start, last = int(match[2], 16), int(match[3], 16)
        require(start <= last < 2**32 and (not result or result[-1][1] <= start),
                "invalid or overlapping memory range")
        result.append((start, last + 1))
    return result


def compare(memory, reserved, tree, size, ramdisk, ramdisk_size):
    bank = (0x60000000, 0xa0000000)
    require(ranges(memory) == [bank], "unexpected DRAM bank")
    blocks = ranges(reserved)
    require(all(bank[0] <= start < end <= bank[1] for start, end in blocks),
            "reservation outside DRAM")
    require((tree, tree + size) in blocks, "no matching DTB-sized reservation")
    require((ramdisk, ramdisk + ramdisk_size) in blocks, "no exact boot ramdisk reservation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("loader", "dtb", "boot", "memory", "reserved"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        dtb = read_local(args.dtb, BOOT)
        length = inspect(read_local(args.boot, BOOT), BOOT, dtb)[2]
        tree, initrd, final = relocate(load(args.loader), dtb, ramdisk_size=length, prepare=lambda blob: blob)
        size = len(final)
        memory = read_local(args.memory, 65536).decode("ascii")
        reserved = read_local(args.reserved, 65536).decode("ascii")
        compare(memory, reserved, tree, size, initrd, length)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    print(f"Stock ranges match DTB candidate {tree:#x}+{size} and ramdisk {initrd:#x}+{length}")
