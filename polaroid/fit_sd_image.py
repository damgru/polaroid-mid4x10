"""Fit the private 4 GiB board diagnostic to a larger SD image file only."""
import argparse
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib

from check_sd_selector import checked_loader
from check_stock import BLOCK, require
from ram.sd_card import copy_sparse
from recover_boot_regions import SLOT, STARTS
from sd_guard import geometry
import sd_idblock

BASE = (4 << 30) // BLOCK
EXTENTS = (90112, 24576, 614400, 4194304, 4939776, 3145728, 8085504, 131072)


def gpt(sectors, guid, entries):
    """Build the exact sfdisk profile used by the board diagnostic."""
    require(len(guid) == 16 and any(guid) and len(entries) == 32 * BLOCK, "invalid GPT data")
    mbr = bytearray(BLOCK)
    mbr[446:458] = bytes.fromhex("00000200eeffffff01000000")
    struct.pack_into("<I", mbr, 458, sectors - 1)
    mbr[510:] = b"\x55\xaa"

    def header(here, other, array):
        data = bytearray(BLOCK)
        struct.pack_into("<8sIIIIQQQQ16sQIII", data, 0, b"EFI PART", 0x10000, 92, 0, 0,
                         here, other, 2048, sectors - 34, guid, array, 128, 128, zlib.crc32(entries))
        struct.pack_into("<I", data, 16, zlib.crc32(data[:92]))
        return data

    return mbr + header(1, sectors - 1, 2) + entries, entries + header(sectors - 1, 1, sectors - 33)


def read_at(stream, sector, length):
    stream.seek(sector * BLOCK)
    data = stream.read(length)
    require(len(data) == length, "short SD image read")
    return data


def profile(data_mib):
    if data_mib == 1536:
        return BASE, EXTENTS
    require(data_mib == 4096, "unsupported Android data size")
    # Compact staging file ends one MiB past metadata, including backup GPT.
    size = 4096 * 2048
    meta = EXTENTS[4] + size
    return meta + EXTENTS[7] + 2048, (*EXTENTS[:5], size, meta, EXTENTS[7])


def inspect(path, sectors, *, data_mib=1536):
    base, extents = profile(data_mib)
    require(sectors >= base, "SD too small for Android data")
    require(not path.is_symlink() and path.is_file() and path.stat().st_size == sectors * BLOCK,
            "expected a regular SD diagnostic of the specified size")
    with path.open("rb") as disk:
        guid = read_at(disk, 1, BLOCK)[56:72]
        entries = read_at(disk, 2, 32 * BLOCK)
        primary, backup = gpt(sectors, guid, entries)
        require(read_at(disk, 0, len(primary)) == primary, "invalid protective MBR or primary GPT")
        require(read_at(disk, sectors - 33, len(backup)) == backup, "invalid backup GPT")
        if sectors > base:
            require(not any(read_at(disk, base - 33, len(backup))), "obsolete backup GPT area in use")
        sd_idblock.verify(read_at(disk, 64, sd_idblock.SIZE))
        checked_loader(read_at(disk, STARTS[0], 4 * SLOT))
        require(not any(read_at(disk, STARTS[1] + 32, 3 * BLOCK)), "nonempty legacy misc command")
    require(geometry(path) == extents, "unexpected guarded partition geometry")
    return guid, entries


def check_sectors(sectors):
    require(type(sectors) is int and BASE < sectors <= (32 << 30) // BLOCK and sectors % 1024 == 0,
            "expected a larger SD sector count in units of 1024 sectors")


def fit(source, output, sectors, *, data_mib=1536):
    check_sectors(sectors)
    require(not output.resolve().is_relative_to(Path(__file__).resolve().parents[1]),
            "choose a private output outside this checkout")
    require(not os.path.lexists(output), "output already exists")
    require(not source.is_symlink() and source.is_file() and source.stat().st_mode & 0o777 == 0o400,
            "expected a private read-only source")
    base, _ = profile(data_mib)
    require(sectors > base, "SD too small for Android data")
    guid, entries = inspect(source, base, data_mib=data_mib)
    primary, backup = gpt(sectors, guid, entries)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / "fitted.raw"
        with source.open("rb") as old, staged.open("xb") as new:
            new.write(primary)
            old.seek(len(primary))
            # Exclude the old backup array and header entirely, leaving a sparse zero gap.
            length = base * BLOCK - len(primary) - len(backup)
            copy_sparse(old, new, length)
            new.seek(sectors * BLOCK - len(backup))
            new.write(backup)
        staged.chmod(0o400)
        require(inspect(staged, sectors, data_mib=data_mib) == (guid, entries), "partition identities changed")
        subprocess.run(["cmp", "-n", str(length), "-i", str(len(primary)), "--", source, staged],
                       check=True, stdout=subprocess.PIPE)
        subprocess.run(["sfdisk", "--verify", staged], check=True, capture_output=True)
        os.link(staged, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sectors", type=int, required=True, help="exact number of 512-byte sectors")
    args = parser.parse_args()
    fit(args.source, args.output, args.sectors)
    print("Private diagnostic resized. No hardware tested or written.")
