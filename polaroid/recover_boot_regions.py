#!/usr/bin/env python3
"""Check local MIDB147PCE51 captures and recover only redundant U-Boot sectors."""
import argparse
import hashlib
from io import BytesIO
import os
from pathlib import Path
import re
import struct
import subprocess

from audit_system import scan
from check_stock import BLOCK, BOOT, PAGE, RECOVERY, align, check_board, read_local, require
from pack_probe import ROOT, reproduce

SLOT = 1024**2
HEADER = 2048
FW_BASE = 8192
# Physical sector starts from stock Linux sysfs, followed by the device end.
STARTS = (16384, 24576, 32768, 65536, 90112, 114688, 180224, 311296, 573440,
          606208, 614400, 4808704, 4939776, 30777344)
NAMES = (b"uboot", b"misc", b"resource", b"kernel", b"boot", b"recovery", b"backup",
         b"cache", b"metadata", b"kpanic", b"system", b"radical_update", b"userdata")


def crc_entry(index):
    value = index << 24
    for _ in range(8):
        value = ((value << 1) ^ (0x04c10db7 if value >> 31 else 0)) & 0xffffffff
    return value


TABLE = tuple(map(crc_entry, range(256)))


def rockchip_crc(data):
    value = 0
    for byte in data:
        value = ((value << 8) & 0xffffffff) ^ TABLE[(value >> 24) ^ byte]
    return value


def checked_payload(data, magic):
    require(len(data) >= 12 and data.startswith(magic), "unexpected Rockchip header")
    size, = struct.unpack_from("<I", data, 4)
    require(0 < size <= len(data) - 12, "invalid Rockchip record size")
    payload = data[8:8 + size]
    stored, = struct.unpack_from("<I", data, 8 + size)
    require(stored and stored == rockchip_crc(payload), "Rockchip record CRC mismatch")
    return payload


def check_layout(param):
    lines = [line for line in param.splitlines() if line.startswith(b"CMDLINE:")]
    require(len(lines) == 1, "expected one active CMDLINE")
    tables = [word for word in lines[0].split() if word.startswith(b"mtdparts=")]
    require(len(tables) == 1, "expected one partition table")
    parts = tables[0].partition(b":")[2].split(b",")
    require(len(parts) == len(NAMES), "wrong partition count")
    extents = {}
    for i, (name, part) in enumerate(zip(NAMES, parts)):
        match = re.fullmatch(rb"(0x[0-9a-fA-F]+|-)@(0x[0-9a-fA-F]+)\(([a-z0-9_]+)\)", part)
        require(match and match[3] == name, "wrong partition order")
        start = int(match[2], 16) + FW_BASE
        require(start == STARTS[i], "partition start mismatch")
        if name == b"userdata":
            require(match[1] == b"-", "userdata must occupy the remainder")
        else:
            require(match[1] != b"-" and int(match[1], 16) == STARTS[i+1] - STARTS[i],
                    "partition size mismatch")
        extents[name] = (start * BLOCK, None if match[1] == b"-" else int(match[1], 16) * BLOCK)
    return extents


def check_prefix(prefix, parameter):
    require(len(prefix) == STARTS[0] * BLOCK and not scan(BytesIO(prefix))[1],
            "missing or marked eMMC prefix")
    ids = [prefix[i*BLOCK:i*BLOCK + SLOT//2] for i in range(64, 4161, 1024)]
    require(all(block == ids[0] for block in ids[1:]) and ids[0].startswith(bytes.fromhex("3b8cdcfc")),
            "ID block copies disagree or have unexpected format")
    require(struct.unpack_from("<I", ids[0], BLOCK + 104)[0] == 0,
            "unexpected eMMC ID block mode")
    require(len(parameter) == 4096 and all(prefix[i*BLOCK:i*BLOCK + 4096] == parameter
            for i in range(FW_BASE, STARTS[0], 1024)), "parameter copies disagree")
    check_layout(checked_payload(parameter, b"PARM"))


def check_slot(slot):
    require(len(slot) == SLOT and slot[:8] == b"LOADER  ", "bad loader slot")
    version, reserved, addr, size, crc, length = struct.unpack_from("<6I", slot, 8)
    require((version, reserved, addr, length) == (0, 0, 0x60000000, 20)
            and 0 < size <= SLOT - HEADER and size % 4 == 0, "unexpected loader geometry")
    payload = slot[HEADER:HEADER + size]
    require(rockchip_crc(payload) == crc, "loader CRC mismatch")
    # Legacy loaderimage identifier. No header or digest is regenerated.
    digest = hashlib.sha1(payload + slot[16:24] + slot[28:32], usedforsecurity=False).digest()
    require(digest == slot[32:52], "loader ID mismatch")
    require(b"U-Boot 2014.10-RK3126-10-g72e8534" in payload, "wrong U-Boot build")


def recover_uboot(data):
    require(len(data) == 4 * SLOT, "expected four U-Boot slots")
    donor = data[SLOT:2*SLOT]
    require(data[SLOT:] == donor * 3 and not scan(BytesIO(donor))[1],
            "need three identical unmarked donor slots")
    check_slot(donor)
    damaged = scan(BytesIO(data[:SLOT]))[1]
    result = bytearray(data)
    for sector in damaged:
        offset = sector * BLOCK
        require(offset >= HEADER, "damaged loader header")
        result[offset:offset+BLOCK] = donor[offset:offset+BLOCK]
    require(result[:SLOT] == donor, "unmarked slot differences")
    return bytes(result), len(damaged)


def marker_report(index, data):
    require(1 <= index <= len(NAMES), "invalid partition number")
    hits = scan(BytesIO(data))[1]
    return f"{NAMES[index - 1].decode()}: unresolved sectors = {len(hits)}"


def audit(folder, reference, dtb):
    def part(i):
        size = (STARTS[i] - STARTS[i-1]) * BLOCK
        data = read_local(folder / f"mmcblk0p{i}.raw", size)
        require(len(data) == size, "truncated partition capture")
        return data

    check_board(dtb)
    check_prefix(read_local(folder / "mmcblk0.raw", STARTS[0]*BLOCK),
                 read_local(reference / "param2.bin", 4096))
    print("Five matching ID blocks and eight matching parameters, active layout verified")
    loader = part(1)
    require(loader == read_local(reference / "uboot.orig", 4*SLOT), "U-Boot captures disagree")
    repaired, count = recover_uboot(loader)
    print(f"U-Boot CRC and legacy ID verified, {count} marked sectors replaced in memory")
    boot = part(5)
    require(boot == read_local(reference / "boot.img", BOOT), "boot captures disagree")
    kernel, resource = reproduce(boot, BOOT, dtb)
    recovery = read_local(reference / "recovery.fixed", RECOVERY)
    require(reproduce(recovery, RECOVERY, dtb) == (kernel, resource)
            and len(recovery) == PAGE + sum(align(struct.unpack_from("<I", recovery, i)[0])
                                             for i in (8, 16, 24))
            and part(6).startswith(recovery),
            "recovery payload mismatch")
    require(checked_payload(part(4), b"KRNL") == kernel, "standalone kernel differs")
    require(part(3).startswith(resource), "active RSCE differs")
    print("Matching boot, recovery prefix, kernel and active resource payloads")
    for i in (2, 3, 4, 5, 6, 7, 10):
        data = part(i)
        print(marker_report(i, data))
        if i == 7:
            old = checked_payload(data[240*BLOCK:240*BLOCK + 4096], b"PARM")
            try:
                check_layout(old)
            except ValueError:
                print("Warning: backup contains a different partition layout, do not restore it")
    return repaired


def save(path, data):
    require(ROOT not in path.resolve().parents and path.resolve() != ROOT,
            "output must be outside checkout")
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    require(path.read_bytes() == data, "readback failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("folder", "reference", "dtb"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--output", type=Path, help="new private U-Boot partition copy only")
    args = parser.parse_args()
    try:
        candidate = audit(args.folder, args.reference, read_local(args.dtb, BOOT))
        if args.output:
            save(args.output, candidate)
            print("Private U-Boot copy read back successfully")
    except (OSError, subprocess.SubprocessError):
        parser.error("check private inputs, fdtget and unused output path")
    except ValueError as exc:
        parser.error(str(exc))
    print("Partial audit only. No verified full restore. Do not flash.")
