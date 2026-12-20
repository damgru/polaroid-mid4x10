"""Read-only evidence of Android user 0 project IDs in a private VM capture.

Scan ext4 inode records including journal copies. Never infer the latest
filesystem state or quota usage from a running VM's overlay.
"""
import argparse
import ctypes
from pathlib import Path
import re
import struct

from check_stock import read_local, require

PROJECTS = {"txt": 1000, "mp3": 1001, "mp4": 1002, "jpg": 1003}
SIZE = 256


def listing(log):
    rows = re.findall(rb"^(\d+) -rw-rw---- 1 (\d+) 1023 12 [^\r\n]+ test\.(txt|mp3|mp4|jpg)\r?$",
                      log, re.M)
    owners = {int(uid) for _, uid, _ in rows}
    files = {int(ino): ext.decode() for ino, _, ext in rows}
    require(len(rows) == len(files) == 4 and set(files.values()) == set(PROJECTS)
            and all(0 < ino < 2**32 for ino in files), "expected four distinct user 0 test files")
    require(len(owners) == 1 and 10000 <= min(owners) < 20000, "expected one app owner")
    return owners.pop(), files


def checksum(seed, ino, inode):
    # Linux fs/ext4/inode.c includes the generation in the initial CRC.
    raw = bytearray(inode)
    raw[124:126] = raw[130:132] = bytes(2)
    data = struct.pack("<I", ino) + raw[100:104] + raw
    crc = ctypes.CDLL("libext2fs.so.2").ext2fs_crc32c_le
    crc.restype = ctypes.c_uint32
    crc.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t]
    return crc(seed, bytes(data), len(data))


def check_records(data, seed, log):
    owner, files = listing(log)
    require(0 <= seed < 2**32, "invalid ext4 checksum seed")
    found = {ino: set() for ino in files}
    prefix = struct.pack("<HHI", 0o100660, owner, 12)
    for match in re.finditer(re.escape(prefix), data):
        pos = match.start()
        if pos % SIZE or pos + SIZE > len(data):
            continue
        inode = data[pos:pos + SIZE]
        if (struct.unpack_from("<HH", inode, 24) != (1023, 1)
                or inode[108:112] != bytes(4) or inode[120:124] != bytes(4)
                or struct.unpack_from("<H", inode, 128)[0] < 32):
            continue
        stored = int.from_bytes(inode[124:126] + inode[130:132], "little")
        for ino in files:
            if checksum(seed, ino, inode) == stored:
                found[ino].add(struct.unpack_from("<I", inode, 156)[0])
    for ino, ext in files.items():
        require(found[ino] == {PROJECTS[ext]}, f"missing, conflicting or wrong project evidence for {ext}")
    return dict(PROJECTS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("listing", type=Path)
    parser.add_argument("seed", type=lambda value: int(value, 0))
    args = parser.parse_args()
    print(check_records(read_local(args.capture, 512 << 20), args.seed,
                        read_local(args.listing, 8 << 20)))
