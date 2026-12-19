#!/usr/bin/env python3
"""Read-only inventory of aligned !RR! read-error markers in local system copies."""
import argparse
from pathlib import Path

SYSTEM_BYTES = 2 * 1024**3
SECTOR = 512
MARKER = b"!RR!"


def scan(stream):
    offset = 0
    hits = set()
    while chunk := stream.read(1024**2):
        pos = chunk.find(MARKER)
        while pos >= 0:
            if pos % SECTOR == 0:
                hits.add((offset + pos) // SECTOR)
            pos = chunk.find(MARKER, pos + len(MARKER))
        offset += len(chunk)
    if not offset or offset % SECTOR or offset > SYSTEM_BYTES:
        raise ValueError("unexpected copy length")
    return offset // SECTOR, hits


def unresolved(reference, copies):
    # A missing suffix of a partial capture cannot provide evidence.
    result = set(reference)
    for count, markers in copies:
        result = {sector for sector in result if sector >= count or sector in markers}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("copies", type=Path, nargs="*")
    args = parser.parse_args()
    scans = []
    for index, path in enumerate([args.reference, *args.copies]):
        if not path.is_file() or path.stat().st_size > SYSTEM_BYTES:
            parser.error("expected a local regular file up to 2 GiB")
        with path.open("rb") as stream:
            try:
                count, hits = scan(stream)
            except ValueError as exc:
                parser.error(str(exc))
        if not index and count * SECTOR != SYSTEM_BYTES:
            parser.error("reference must be a full 2 GiB system image")
        print(f"Copy {index}: {count} sectors, {len(hits)} aligned markers")
        scans.append((count, hits))
    missing = unresolved(scans[0][1], scans[1:])
    blocks = sorted({sector // 8 for sector in missing})
    print(f"Markers without unmarked alternatives: {len(missing)} in {len(blocks)} 4 KiB blocks")
    if blocks:
        print("First affected block numbers:", *blocks[:16])
    print("Unmarked bytes are not proof of integrity. No copies were merged.")
    return int(bool(scans[0][1]))


if __name__ == "__main__":
    raise SystemExit(main())
