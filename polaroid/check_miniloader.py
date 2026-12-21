"""Offline byte comparison of the five MID4X10 ID blocks with a specific RK3126 BOOT file."""
import argparse
import hashlib
from pathlib import Path
import struct

from check_stock import BLOCK, read_local, require
from recover_boot_regions import STARTS, check_prefix, rockchip_crc

# Pin the public comparison file, not any private tablet data.
REFERENCE = "1812592baae383bc4a877504ed4d1c0a785e33c8dc0a359528aea112c676a7e6"
OLD_REFERENCE = "537c3ff6a9eec0a7dad6f46e596da301c4073e33463e6e6387835e6e4cae8d8e"
PACKAGE_SIZE = 117070
ENTRIES = (
    (1, "RK3126_DDR3_300M_V2", 4096),
    (2, "rk312xusbplug_sdr", 45056),
    (4, "FlashData", 4096),
    (4, "FlashBoot", 63488),
)
ENTRY = struct.Struct("<BI40sIII")


def flash_sections(package):
    require(len(package) == PACKAGE_SIZE, "unexpected MiniLoader length")
    require(rockchip_crc(package[:-4]) == struct.unpack_from("<I", package, len(package) - 4)[0],
            "MiniLoader CRC mismatch")
    require(struct.unpack_from("<4sHIIH5BI", package) ==
            (b"BOOT", 102, 0x225, 0, 2015, 5, 27, 21, 9, 55, 0x33313241),
            "expected the RK3126 MiniLoader 2.25 comparison build")
    for i, (count, index) in enumerate(((1, 0), (1, 1), (2, 2))):
        require(struct.unpack_from("<BIB", package, 25 + 6 * i) ==
                (count, 102 + index * ENTRY.size, ENTRY.size), "bad MiniLoader directory")
    offset = 102 + len(ENTRIES) * ENTRY.size
    sections = []
    for i, (kind, name, size) in enumerate(ENTRIES):
        require(ENTRY.unpack_from(package, 102 + i * ENTRY.size) ==
                (ENTRY.size, kind, name.encode("utf-16le").ljust(40, b"\0"), offset, size, 0),
                "unexpected MiniLoader section")
        if kind == 4:
            sections.append(package[offset:offset + size])
        offset += size
    require(offset == len(package) - 4 and hashlib.sha256(package).hexdigest() == REFERENCE,
            "unrecognized comparison file")
    return sections


def compare(prefix, parameter, package):
    check_prefix(prefix, parameter)
    data, boot = flash_sections(package)
    # check_prefix already compared all five complete 512 KiB copies.
    sector = 65 * BLOCK
    require(struct.unpack_from("<3H", prefix, sector + 18) == (0x2015, 0x0527, 0x0225),
            "unexpected ID block date or version")
    require(struct.unpack_from("<5H", prefix, sector + 502) == (0, 1, 2, 3, 4),
            "unexpected ID block index table")
    start = 68 * BLOCK
    middle = start + len(data)
    end = middle + len(boot)
    require(struct.unpack_from("<HH", prefix, sector + 96) == (136, 1) and end == 200 * BLOCK,
            "unexpected flash information extent")
    require(prefix[start:middle] == data, "FlashData mismatch")
    require(prefix[middle:end] == boot, "FlashBoot mismatch")


def check_backup(path):
    require(path.is_file() and not path.is_symlink() and
            path.stat().st_size == (STARTS[7] - STARTS[6]) * BLOCK, "expected full backup partition file")
    with path.open("rb") as stream:
        stream.seek(4096)
        package = stream.read(PACKAGE_SIZE)
    require(len(package) == PACKAGE_SIZE and hashlib.sha256(package).hexdigest() == OLD_REFERENCE,
            "backup does not contain the known 2.19 package")
    require(struct.unpack_from("<4sHIIH5BI", package) ==
            (b"BOOT", 102, 0x219, 0, 2014, 10, 31, 15, 36, 34, 0x33313241) and
            rockchip_crc(package[:-4]) == struct.unpack_from("<I", package, PACKAGE_SIZE - 4)[0],
            "unexpected backup loader metadata or CRC")


def audit(prefix, parameter, package):
    for path in (prefix, parameter, package):
        require(not path.is_symlink() and path.is_file(), "expected regular offline files")
    compare(read_local(prefix, STARTS[0] * BLOCK), read_local(parameter, 4096),
            read_local(package, 128 * 1024))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("parameter", type=Path)
    parser.add_argument("package", type=Path)
    parser.add_argument("--backup", type=Path, help="check the older MiniLoader in a private mmcblk0p7.raw")
    args = parser.parse_args()
    audit(args.prefix, args.parameter, args.package)
    print("PASS five ID blocks: 2015-05-27 v2.25, 4096 FlashData and 63488 FlashBoot bytes match")
    if args.backup:
        check_backup(args.backup)
        print("WARNING backup contains MiniLoader 2.19, not the active 2.25. Do not restore it.")
    print("USB stages not validated. No device access or recovery boot.")
