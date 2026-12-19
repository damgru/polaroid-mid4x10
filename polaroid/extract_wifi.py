#!/usr/bin/env python3
"""Stage the known RTL8723BS NIC image from matching stock boot and recovery."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess

from check_stock import read_local, require
import stock_kernel

NAME = "rtl8723bs_nic.bin"
SHA256 = "a52b5a7be4841b4b2839eddf5122b3300a3610866abe4bb3c3c9e444c8ab7969"
OFFSET = 0xcc9c24
SIZE = 32108


def validate(data):
    require(len(data) == SIZE, "incorrect NIC image length")
    require(struct.unpack_from("<HBBHH", data) == (0x5301, 0x10, 0, 35, 0), "unexpected RTL8723B header")
    require(struct.unpack_from("<H", data, 12)[0] + 32 == SIZE, "incorrect NIC RAM length")
    require(hashlib.sha256(data).hexdigest() == SHA256, "unknown NIC payload")


def extract(kernel):
    raw = stock_kernel.decompress(kernel)
    end = OFFSET + SIZE
    require(len(raw) >= end + 4 and struct.unpack_from("<I", raw, end)[0] == SIZE,
            "incorrect embedded NIC length")
    data = raw[OFFSET:end]
    validate(data)
    return data


def load(directory):
    path = directory / NAME
    require(not directory.is_symlink() and not path.is_symlink(), "expected regular NIC firmware")
    data = read_local(path, SIZE)
    validate(data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dtb", "boot", "recovery", "directory"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        kernel = stock_kernel.matched_kernel(args.dtb, args.boot, args.recovery)
        stock_kernel.save(args.directory, NAME, extract(kernel))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print("Verified and staged the private RTL8723BS NIC image")
