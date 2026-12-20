#!/usr/bin/env python3
"""Make a private, unshared ext4 working copy of a trusted Android VM image."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from check_stock import require
from image_boot import raw_system


def shared(image):
    header = subprocess.check_output(["dumpe2fs", "-h", image], stderr=subprocess.PIPE,
                                     env=dict(os.environ, LC_ALL="C"))
    lines = [line for line in header.splitlines() if line.startswith(b"Filesystem features:")]
    require(len(lines) == 1, "cannot determine ext4 features")
    return b"shared_blocks" in lines[0].split()


def prepare(source, output):
    parent = output.parent.resolve(strict=True)
    require(not parent.is_relative_to(Path(__file__).resolve().parents[1]),
            "choose a private output outside this checkout")
    require(not os.path.lexists(output), "output already exists")
    with tempfile.TemporaryDirectory(dir=parent) as directory:
        tmp = Path(directory)
        raw = raw_system(source, tmp)
        work = tmp / "private.raw"
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", raw, work], check=True)
        work.chmod(0o600)
        if shared(work):
            result = subprocess.run(["e2fsck", "-fy", "-E", "unshare_blocks", work],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            require(result.returncode in (0, 1), "failed to unshare ext4 blocks")
        require(not shared(work), "shared ext4 blocks remain")
        require(work.stat().st_size == raw.stat().st_size, "unexpected size change")
        subprocess.run(["e2fsck", "-fn", work], check=True, capture_output=True)
        # Same filesystem, atomic publication. Never overwrite another writer.
        os.link(work, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.source, args.output)
    print("Private ext4 VM copy ready. Verify file contents again after edits.")
