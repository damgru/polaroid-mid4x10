"""Decode one VKMS camera preview from a QEMU serial log."""
from io import BytesIO
from pathlib import Path
import re
import sys
import zlib

POLAROID = str(Path(__file__).resolve().parents[1])
if POLAROID not in sys.path:
    sys.path.insert(0, POLAROID)
from capture_win0 import HEIGHT, WIDTH, _png


ROW = WIDTH * 3
SIZE = ROW * HEIGHT
# zlib compressBound for the guest's compress2 call.
MAX_COMPRESSED = SIZE + (SIZE >> 12) + (SIZE >> 14) + (SIZE >> 25) + 13


def preview_png(log: bytes) -> bytes:
    """Return a lossless RGB PNG or raise ValueError on a broken capture."""
    payload = bytearray()
    ended = False
    for line in BytesIO(log):
        if b"CIF RGB" not in line:
            continue
        if ended:
            raise ValueError("unexpected CIF RGB record after end")
        if line.endswith(b"\r\n"):
            line = line[:-2] + b"\n"
        if line == b"CIF RGB end %d\n" % len(payload):
            ended = True
            continue
        match = re.fullmatch(rb"CIF RGB ([0-9]{1,7}) ((?:[0-9a-f]{2}){1,256})\n", line)
        if not match or match[1] != str(len(payload)).encode():
            raise ValueError(f"invalid CIF RGB record at byte {len(payload)}")
        payload.extend(bytes.fromhex(match[2].decode()))
        if len(payload) > MAX_COMPRESSED:
            raise ValueError("oversized compressed CIF RGB frame")
    if not ended or not payload:
        raise ValueError("missing CIF RGB data or end record")

    decoder = zlib.decompressobj()
    try:
        rgb = decoder.decompress(payload, SIZE + 1)
    except zlib.error as exc:
        raise ValueError("corrupt CIF RGB stream") from exc
    if len(rgb) != SIZE or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError("expected exactly one 1024x600 RGB frame")
    return _png(WIDTH, HEIGHT, b"".join(b"\0" + rgb[i:i + ROW] for i in range(0, SIZE, ROW)))
