#!/usr/bin/env python3
"""Read-only size preflight for the built product, independent of host loop devices."""
import argparse
from pathlib import Path
import struct
import zipfile

from check_stock import read_local, require
from ram.sd_card import DATA_SIZE
from sd_boot import stock_layout


def expanded_size(image):
    require(image.is_file() and not image.is_symlink(), "expected a local system image")
    with image.open("rb") as stream:
        header = stream.read(28)
    require(len(header) == 28, "truncated system image")
    magic, major, minor, file_header, chunk_header, block, count, chunks, _ = struct.unpack(
        "<I4H4I", header)
    if magic == 0xED26FF3A:
        require((major, minor, file_header, chunk_header) == (1, 0, 28, 12)
                and block == 4096 and count and chunks, "unsupported sparse geometry")
        return block * count
    length = image.stat().st_size
    require(length % 4096 == 0, "unaligned raw image")
    return length


def capex_space(system):
    require(system.is_dir(), "missing product system staging tree")
    sizes = []
    for path in system.rglob("*.capex"):
        if path.parent.name != "apex" or path.is_symlink():
            continue
        with zipfile.ZipFile(path) as package:
            original = [i.file_size for i in package.infolist() if i.filename == "original_apex"]
        require(len(original) == 1 and original[0] > 0, "invalid compressed APEX")
        sizes.append((original[0] + 4095) // 4096 * 4096)
    return len(sizes), sum(sizes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", type=Path)
    parser.add_argument("parameter", type=Path)
    parser.add_argument("--data-bytes", type=int, default=DATA_SIZE,
                        help="external data slot size (default: small init test disk)")
    args = parser.parse_args()
    layout = stock_layout(read_local(args.parameter, 4096))
    size = expanded_size(args.product / "system.img")
    count, data = capex_space(args.product / "system")
    print(f"Expanded system bytes: {size} / {layout.system_size}")
    print(f"Staged CAPEX packages: {count}, unpacked bytes: {data} / {args.data_bytes}")
    require(size <= layout.system_size, "expanded image exceeds stock system partition")
    require(data < args.data_bytes, "CAPEX alone exhausts the external data partition")


if __name__ == "__main__":
    main()
