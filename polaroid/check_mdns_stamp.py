"""Validate the possible mDNS build string from two local stock captures."""
import argparse
from hashlib import sha256
from pathlib import Path

from check_stock import require
from stock_elf import MDNS, GAP_BYTES, restore

STAMP = b"Oct 16 2015 13:24:59"
LEGACY = b"Sep  6 2015 15:38:37"
START = 14585
END = START + len(STAMP)
EXPECTED = "783513f473b630f4cb5602e5fa4b21b293ae394f4c0906df36c23c27da919158"


def reconstruct(primary, donor, block):
    old = restore(MDNS, primary, donor)
    offset = MDNS.gap % 4096
    require(len(block) == 4096 and block[offset:offset + GAP_BYTES] ==
            primary[MDNS.gap:MDNS.gap + GAP_BYTES], "different Loader sample")
    prefix = b"@(#) libdns_sd mDNSResponderVersion ("
    field = slice(START - len(prefix), END + 2)
    require(primary[field] == prefix + STAMP + b")\0" and
            old[field] == prefix + LEGACY + b")\0", "unexpected version string")
    # Descriptive comparison only. The first 88 bytes differ in structure
    # from the tail. No byte beyond that boundary is assumed reliable.
    aligned = []
    alternatives = []
    for i in range(MDNS.gap, MDNS.gap + GAP_BYTES, 512):
        tail = primary[i + 88:i + 512]

        def matches(data, j):
            return sum(a == b for a, b in zip(tail, data[j + 88:j + 512]))

        aligned.append(matches(donor, i))
        alternatives.append(max(matches(primary, j) for j in range(0, len(primary) - 511, 512)
                                if j != i))
    require(min(aligned) >= 406 and max(alternatives) < 100, "ambiguous sector tail")
    candidate = old[:START] + primary[START:END] + old[END:]
    require(sha256(candidate).hexdigest() == EXPECTED, "different mDNS candidate")
    return candidate


def read(image, sample):
    require(image.is_file() and sample.is_file(), "expected regular private files")
    with image.open("rb") as stream:
        stream.seek(MDNS.block * 4096)
        primary = stream.read(MDNS.length)
        stream.seek(MDNS.mirror * 4096)
        donor = stream.read(MDNS.mirror_length)
    with sample.open("rb") as stream:
        return primary, donor, stream.read(4097)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("sample", type=Path)
    args = parser.parse_args()
    try:
        reconstruct(*read(args.original, args.sample))
    except (ValueError, OSError) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "Cannot read private inputs")
    print("Both damaged captures contain the same possible build string. Nine donor bytes differ.")
    print("A repeated damaged sector does not establish a factory checksum.")
