#!/usr/bin/env python3
"""Identify known cache write risks in the stock recovery. Never certify a safe boot."""
import argparse
from pathlib import Path
import stat
import zlib

from check_stock import PAGE, RECOVERY, align, inspect, read_local, require


def scripts(payload):
    """Read only the three boot scripts from a bounded newc archive in memory."""
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    data = decoder.decompress(payload, 8 << 20)
    require(decoder.eof and decoder.unused_data in (b"", b"\0\0"), "unexpected recovery gzip stream")
    wanted = {b"init.rc", b"init.bootmode.emmc.rc", b"init.bootmode.unknown.rc"}
    found = {}
    pos = 0
    while pos < len(data):
        header = data[pos:pos + 110]
        require(len(header) == 110 and header.startswith(b"070701"), "expected newc header")
        require(all(c in b"0123456789abcdefABCDEF" for c in header[6:]), "invalid newc fields")
        mode, size, length = (int(header[i:i + 8], 16) for i in (14, 54, 94))
        pos += 110
        name = data[pos:pos + length]
        require(1 < length <= 4096 and name.endswith(b"\0") and name.count(b"\0") == 1,
                "bad archive name")
        name = name[:-1]
        body = (pos + length + 3) & ~3
        pos = (body + size + 3) & ~3
        require(pos <= len(data), "truncated archive entry")
        if name == b"TRAILER!!!":
            require(not size and not any(data[pos:]) and found.keys() == wanted,
                    "incomplete or unexpected recovery archive")
            return found
        if name in wanted:
            require(stat.S_ISREG(mode) and name not in found and size <= 65536,
                    "invalid or repeated recovery script")
            found[name] = data[body:body + size]
    raise ValueError("missing newc trailer")


def check_risks(payload):
    files = scripts(payload)
    lines = [line.split() for line in files[b"init.rc"].splitlines()]
    require([b"import", b"/init.bootmode.${ro.bootmode}.rc"] in lines and
            [b"trigger", b"fs"] in lines and [b"service", b"recovery", b"/sbin/recovery"] in lines,
            "unrecognized recovery startup")
    for mode, source in ((b"emmc", b"/dev/block/platform/emmc/by-name/cache"),
                         (b"unknown", b"mtd@cache")):
        section = None
        mounts = []
        for line in files[b"init.bootmode." + mode + b".rc"].splitlines():
            fields = line.partition(b"#")[0].split()
            if fields[:1] in ([b"on"], [b"service"], [b"import"]):
                section = fields
            elif section == [b"on", b"fs"] and fields[:4] == [b"mount", b"ext4", source, b"/cache"]:
                mounts.append(fields[4:])
        require(len(mounts) == 1 and b"discard" in mounts[0] and b"ro" not in mounts[0],
                "unexpected recovery cache mount")


def check_image(tree, recovery):
    image = read_local(recovery, RECOVERY)
    kernel, _, size, _ = inspect(image, RECOVERY, read_local(tree, 128 << 10))
    start = PAGE + align(len(kernel))
    check_risks(image[start:start + size])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("recovery", type=Path)
    args = parser.parse_args()
    try:
        check_image(args.tree, args.recovery)
    except (OSError, ValueError, zlib.error):
        parser.error("unrecognized input or mount policy, write safety unknown")
    print("UNSAFE for read-only rescue: both stock bootmode scripts request /cache with discard and no ro")
    raise SystemExit(1)
