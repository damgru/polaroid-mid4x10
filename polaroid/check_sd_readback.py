"""Read-only comparison of a reinserted Linux reader with a private SD image.

Use a whole disk name such as sdb, never a partition. Run only on a reader
identified independently after removal and reinsertion. A match proves byte
equality, not bootability, device identity or successful recovery.
"""
import argparse
import os
import re
from pathlib import Path
import stat
import subprocess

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


def check_gaps(image, size, regions):
    """Read every byte outside the validated probe regions, including sparse holes."""
    zero = bytes(8192 * BLOCK)
    pos = 0
    for start, length in sorted(regions) + [(size, 0)]:
        require(pos <= start and 0 <= length <= size - start, "invalid probe region")
        image.seek(pos)
        while pos < start:
            chunk = min(len(zero), start - pos)
            data = image.read(chunk)
            require(len(data) == chunk, f"short reference at LBA {(pos + len(data)) // BLOCK}")
            if data != zero[:chunk]:
                index = re.search(rb"[^\x00]", data).start()
                raise ValueError(f"unexpected probe data at LBA {(pos + index) // BLOCK}")
            pos += chunk
        pos = start + length


def identity(name, count, root=Path("/sys/class/block")):
    match_reader(count, name, root, android=False)
    disk = root / name
    major, minor = (disk / "dev").read_text().strip().split(":")
    sequence = int((disk / "diskseq").read_text())
    require(sequence > 0, "missing disk sequence")
    return os.makedev(int(major), int(minor)), sequence


def verify(path, name, *, probe=None, panel=False, zero_gaps=False, snapshot=None):
    require(not snapshot or (probe and not panel), "snapshot requires an isolated probe")
    require(probe is not None or (name is not None and not panel), "missing probe inputs")
    require(not zero_gaps or probe is not None, "gap checks require probe inputs")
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
        if probe is not None:
            from probe_sd import validated_probe, check_slots
            _, payload, _, _, record = validated_probe(*probe, panel=panel, snapshot=snapshot)
            check_slots(image, payload, record)
            if zero_gaps:
                from probe_sd import BOOT, BOOT_LBA, SLOT, STARTS, parameter_slots
                regions = [(64 * BLOCK, sd_idblock.SIZE), (STARTS[0] * BLOCK, 4 * SLOT),
                           (BOOT_LBA * BLOCK, BOOT)]
                regions.extend((offset, len(record)) for offset in parameter_slots())
                check_gaps(image, before.st_size, regions)
        if name is not None:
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
    parser.add_argument("--probe", nargs=3, type=Path, metavar=("BUILD", "IMG", "PARM"),
                        help="validate the diskless SD wait kernel, PID 1 and boot slots before reader access")
    parser.add_argument("--zero-gaps", action="store_true",
                        help="also check every unused byte in the diskless probe reference")
    parser.add_argument("--snapshot", choices=("radio", "camera", "iomux", "irq"), help="require a GRF or AXP192 diagnostic with --probe")
    parser.add_argument("--panel", action="store_true", help="expect the LVDS probe with --probe")
    parser.add_argument("--reference-only", action="store_true", help="check --probe without a device")
    parser.add_argument("reader", nargs="?", help="whole disk name from /sys/class/block")
    args = parser.parse_args()
    if args.reference_only != (args.reader is None):
        parser.error("provide either a reader or --reference-only")
    if (args.reference_only or args.panel or args.zero_gaps) and not args.probe:
        parser.error("--reference-only, --zero-gaps and --panel require --probe")
    try:
        count = verify(args.image, args.reader, probe=args.probe, panel=args.panel, zero_gaps=args.zero_gaps,
                       snapshot=args.snapshot)
    except (OSError, ValueError, ImportError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Readback failed: {error}\n")
    if args.reference_only and args.zero_gaps:
        print(f"Checked probe regions and empty gaps across {count} sectors. No reader accessed.")
    elif args.reference_only:
        print("Checked reference ID block, parameters and probe slot only. No reader accessed.")
    else:
        print(f"Matched all {count} sectors. Physical boot and recovery remain unverified.")
