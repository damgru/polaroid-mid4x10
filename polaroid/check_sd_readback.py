"""Read-only comparison of a reinserted Linux reader with a private SD image.

Use a whole disk name such as sdb, never a partition. Run only on a reader
identified independently after removal and reinsertion. A match proves byte
equality, not bootability, device identity or successful recovery.
"""
import argparse
import os
from pathlib import Path
import stat

from check_stock import BLOCK, require
from check_stock_sd_host import match_reader
from fit_sd_image import check_sectors
import sd_idblock


def compare(image, reader, count):
    for start in range(0, count, 8192):
        length = min(count - start, 8192) * BLOCK
        expected = image.read(length)
        actual = reader.read(length)
        require(len(expected) == length, f"short reference at LBA {start}")
        require(len(actual) == length, f"short read at LBA {start + len(actual) // BLOCK}")
        if expected != actual:
            for offset in range(0, length, BLOCK):
                if expected[offset:offset + BLOCK] != actual[offset:offset + BLOCK]:
                    raise ValueError(f"mismatch at LBA {start + offset // BLOCK}")
    require(not image.read(1) and not reader.read(1), "unexpected trailing data")


def identity(name, count, root=Path("/sys/class/block")):
    match_reader(count, name, root, android=False)
    disk = root / name
    major, minor = (disk / "dev").read_text().strip().split(":")
    sequence = int((disk / "diskseq").read_text())
    require(sequence > 0, "missing disk sequence")
    return os.makedev(int(major), int(minor)), sequence


def verify(path, name):
    require(path.is_file() and not path.is_symlink(), "expected a regular image")
    with path.open("rb") as image:
        before = os.fstat(image.fileno())
        require(stat.S_ISREG(before.st_mode) and stat.S_IMODE(before.st_mode) == 0o400,
                "expected a private read-only image")
        count, tail = divmod(before.st_size, BLOCK)
        check_sectors(count)
        require(not tail, "unaligned image")
        image.seek(64 * BLOCK)
        sd_idblock.verify(image.read(sd_idblock.SIZE))
        image.seek(0)
        device, sequence = identity(name, count)
        # Exclusive block-device open fails for mounted media. Never write,
        # unmount, flush caches or accept a path supplied in place of a name.
        fd = os.open(Path("/dev") / name, os.O_RDONLY | os.O_EXCL | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb", buffering=0) as reader:
            info = os.fstat(fd)
            require(stat.S_ISBLK(info.st_mode) and info.st_rdev == device, "reader changed")
            require(identity(name, count) == (device, sequence), "reader changed before readback")
            require(reader.seek(0, os.SEEK_END) == before.st_size, "unexpected device length")
            reader.seek(0)
            compare(image, reader, count)
            require(identity(name, count) == (device, sequence), "reader changed during readback")
        after = os.fstat(image.fileno())
        require((before.st_ctime_ns, before.st_mtime_ns) == (after.st_ctime_ns, after.st_mtime_ns)
                and os.path.samestat(before, path.lstat()), "reference changed during readback")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("reader", help="whole disk name from /sys/class/block")
    args = parser.parse_args()
    try:
        count = verify(args.image, args.reader)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Readback failed: {error}\n")
    print(f"Matched all {count} sectors. Physical boot and recovery remain unverified.")
