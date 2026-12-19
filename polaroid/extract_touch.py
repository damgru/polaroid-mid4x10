#!/usr/bin/env python3
"""Extract the known MIDB147PCE51 Silead table to a private local directory."""
import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess

from check_stock import BOOT, RECOVERY, check_board, inspect, read_local, require

STREAM_SHA256 = "ee7e1f12990c7f76a3350394de511fd504922e4b74f163f1c4d1108467c6d4bc"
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


def extract(kernel):
    # The earlier LZO magic in the decompressor is not a compressed stream.
    stream = kernel[13957:7175072]
    require(hashlib.sha256(stream).hexdigest() == STREAM_SHA256, "unknown kernel stream")
    raw = subprocess.run(["lzop", "-dc"], input=stream, stdout=subprocess.PIPE,
                         check=True, timeout=30).stdout
    require(len(raw) == 14278840, "unexpected uncompressed kernel size")
    table = raw[0x91a5d0:0x923e70]
    validate(table)
    return table


def save(directory, table):
    target = directory.resolve() / NAME
    require(Path(__file__).resolve().parents[1] not in target.parents, "use a private directory outside the repository")
    with os.fdopen(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
        out.write(table)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dtb", "boot", "recovery", "directory"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        dtb = read_local(args.dtb, BOOT)
        check_board(dtb)
        boot = inspect(read_local(args.boot, BOOT), BOOT, dtb)
        recovery = inspect(read_local(args.recovery, RECOVERY), RECOVERY, dtb)
        require(boot[:2] == recovery[:2], "kernel or resources differ between images")
        save(args.directory, extract(boot[0]))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(f"Verified {len(PAGES)} pages, saved private {NAME}")


if __name__ == "__main__":
    main()
