#!/usr/bin/env python3
"""Compare bounded private RockUSB samples against the stock captures. No USB access."""
import argparse
from pathlib import Path
import struct

from audit_system import MARKER, SYSTEM_BYTES
from check_stock import BLOCK, read_local, require
from recover_boot_regions import FW_BASE, check_layout, checked_payload
from stock_elf import GAP_BYTES, LIBRARIES

SIZE = 4096


def lba(layout, name, offset=0):
    start, length = layout[name]
    require(length and offset >= 0 and offset % SIZE == 0 and offset + SIZE <= length,
            "sample outside partition")
    return (start + offset) // BLOCK - FW_BASE


def check_superblock(sample, reference):
    require(len(sample) == len(reference) == SIZE, "short superblock sample")
    base = 1024
    require(struct.unpack_from("<H", sample, base + 56)[0] == 0xef53, "missing ext4 signature")
    # Ignore mount time, mount count, last mount path and lifetime KiB written only.
    masked = bytearray(sample)
    for start, count in ((44, 4), (52, 2), (136, 64), (376, 8)):
        field = slice(base + start, base + start + count)
        masked[field] = reference[field]
    require(masked == reference, "system differs outside mount statistics")
    return bool(struct.unpack_from("<H", sample, base + 58)[0] & 2)


def compare_gap(sample, reference, offset):
    require(len(sample) == len(reference) == SIZE and offset in (0, SIZE - GAP_BYTES),
            "invalid library sample")
    missing = 0
    for pos in range(0, SIZE, BLOCK):
        if sample.startswith(MARKER, pos):
            require(offset <= pos < offset + GAP_BYTES, "new read error outside repair")
            missing += 1
        else:
            require(sample[pos:pos+BLOCK] == reference[pos:pos+BLOCK], "readable library sector differs")
    return missing


def audit(samples, reference, system):
    def sample(number):
        data = read_local(samples / f"sample-{number}", SIZE)
        require(len(data) == SIZE, "short loader read")
        return data

    parameter = sample(0)
    require(parameter == read_local(reference / "param2.bin", SIZE), "wrong parameter copy")
    layout = check_layout(checked_payload(parameter, b"PARM"))
    for name, file in ((b"boot", "boot.img"), (b"recovery", "recovery.fixed")):
        path = reference / file
        require(path.is_file(), "missing stock image")
        with path.open("rb") as stream:
            data = stream.read(SIZE)
        require(data.startswith(b"ANDROID!") and sample(lba(layout, name)) == data, "boot header mismatch")
    print("Parameter record and first 4096 bytes of boot and recovery match")
    require(system.is_file() and system.stat().st_size == SYSTEM_BYTES, "expected local 2 GiB system")
    with system.open("rb") as stream:
        errors = check_superblock(sample(lba(layout, b"system")), stream.read(SIZE))
        print(f"System header matches outside mount statistics, EXT4_ERROR_FS={int(errors)}")
        for lib in LIBRARIES:
            offset = lib.block * SIZE + lib.gap
            start = offset - offset % SIZE
            stream.seek(start)
            missing = compare_gap(sample(lba(layout, b"system", start)), stream.read(SIZE), offset - start)
            print(f"{lib.path}: {missing} unreadable sectors in provisional repair")
    print("Sampling only. Full recovery and storage health remain unverified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("samples", "reference", "system"):
        parser.add_argument(key, type=Path)
    try:
        audit(**vars(parser.parse_args()))
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc) if isinstance(exc, ValueError) else "Cannot read private samples") from None
