#!/usr/bin/env python3
"""Extract the known MIDB147PCE51 Silead table to a private local directory."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess

from check_stock import read_local, require
import stock_kernel

TABLE_SHA256 = "513f79eb20f1f01c7e3fec970486f0679a24baa6590b75074a60b43a78fc64f6"
PAGES = (*range(2, 10), 30, 31, 0, 1, *range(26, 30), *range(32, 164))
PAGE_BYTES = 33 * 8
NAME = "midb147pce51.fw"


def validate(table):
    require(len(table) == PAGE_BYTES * len(PAGES), "truncated firmware")
    for index, page in enumerate(PAGES):
        start = index * PAGE_BYTES
        require(struct.unpack_from("<II", table, start) == (0xf0, page), "unexpected page")
        for reg in range(0, 128, 4):
            require(struct.unpack_from("<I", table, start + 8 + reg * 2)[0] == reg,
                    "unexpected register")
    require(hashlib.sha256(table).hexdigest() == TABLE_SHA256, "unknown firmware payload")


def profile(table):
    """Report fields of the pinned firmware, never a hardware ID read."""
    validate(table)

    def word(page, register):
        offset = PAGES.index(page) * PAGE_BYTES + 8 + 2 * register
        return struct.unpack_from("<I", table, offset + 4)[0]

    return word(0xa3, 0), word(6, 0x28), word(6, 0x24)


def extract(kernel):
    raw = stock_kernel.decompress(kernel)
    table = raw[0x91a5d0:0x923e70]
    validate(table)
    return table


def save(directory, table):
    stock_kernel.save(directory, NAME, table)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dtb", "boot", "recovery", "directory"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        table = extract(stock_kernel.matched_kernel(args.dtb, args.boot, args.recovery))
        marker, x, y = profile(table)
        save(args.directory, table)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(f"Verified {len(PAGES)} pages, saved private {NAME}")
    print(f"Firmware marker {marker:#x}, axis values {x}x{y}. Physical chip ID unverified.")


if __name__ == "__main__":
    main()
