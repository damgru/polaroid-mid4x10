"""Verify metadata reuse across two controlled Android VM shutdowns."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require
from image_boot import check_metadata


def verify_pair(first, second):
    identities = []
    for log in (first, second):
        check_metadata(log)
        ids = re.findall(rb"EXT4-fs \(mmcblk0p4\): mounted filesystem ([0-9a-f-]{36}) r/w ", log)
        require(len(ids) == 1, "expected one writable metadata mount")
        identities.append(ids[0])
        pos = 0
        for pattern in (
            rb"Service 'early_system_aconfigd_platform_init' \(pid \d+\) exited with status 0 ",
            rb"apexd: Marking APEXd as activated",
            rb"Service 'art_boot' \(pid \d+\) exited with status 0 ",
            rb"Umounted /dev/block/mmcblk0p4:/metadata ",
            rb"Reboot ending, jumping to kernel",
        ):
            stage = re.search(pattern, log[pos:])
            require(stage, "missing or failed metadata boot stage: " + pattern.decode())
            pos += stage.end()
    require(identities[0] == identities[1], "different metadata volume")
    require(b"copy system storage files to persist and boot directories" in first, "first boot lacks provisioning")
    for name in (b"system", b"system_ext", b"product", b"vendor"):
        message = b"reuse boot storage files for container " + name
        before = second.split(b"Service 'early_system_aconfigd_platform_init'", 1)[0]
        require(re.search(re.escape(message) + rb"\r?$", before, re.M),
                "missing aconfig reuse for " + name.decode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args()
    verify_pair(*(read_local(path, 64 << 20) for path in (args.first, args.second)))
    print("Both guests activated APEX and unmounted metadata. Four aconfig stores reused.")
