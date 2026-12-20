"""Private named firmware extraction from the matched Polaroid kernel."""
import hashlib
import os
from pathlib import Path
import struct
import subprocess

from check_stock import BOOT, RECOVERY, check_board, inspect, read_local, require

STREAM_SHA256 = "ee7e1f12990c7f76a3350394de511fd504922e4b74f163f1c4d1108467c6d4bc"


def matched_kernel(dtb_path, boot_path, recovery_path):
    dtb = read_local(dtb_path, BOOT)
    check_board(dtb)
    boot = inspect(read_local(boot_path, BOOT), BOOT, dtb)
    recovery = inspect(read_local(recovery_path, RECOVERY), RECOVERY, dtb)
    require(boot[:2] == recovery[:2], "kernel or resources differ between images")
    return boot[0]


def decompress(kernel):
    # The earlier LZO magic in the decompressor is not a compressed stream.
    stream = kernel[13957:7175072]
    require(hashlib.sha256(stream).hexdigest() == STREAM_SHA256, "unknown kernel stream")
    raw = subprocess.run(["lzop", "-dc"], input=stream, stdout=subprocess.PIPE,
                         check=True, timeout=30).stdout
    require(len(raw) == 14278840, "unexpected uncompressed kernel size")
    return raw


def save(directory, name, data):
    require(name and name not in (".", "..") and Path(name).name == name, "expected firmware basename")
    target = directory.resolve() / name
    require(Path(__file__).resolve().parents[1] not in target.parents, "use a private directory outside the repository")
    with os.fdopen(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
        out.write(data)


# This layout is specific to the stream pinned by stock_kernel.decompress.
SYMBOL_COUNT = 82836


def align(n):
    return (n + 15) & ~15


def kernel_symbols(raw, count=SYMBOL_COUNT):
    """Iterate the pinned stock kernel's names and addresses in memory."""
    header = struct.pack("<I12x", count)
    start = raw.find(header)
    require(start >= 4 * count and raw.count(header) == 1, "unexpected symbol count field")
    addresses = struct.unpack_from(f"<{count}I", raw, start - 4 * count)
    require(all(a <= b for a, b in zip(addresses, addresses[1:])), "unordered symbols")

    # ARM 3.10 kallsyms uses a byte length and a marker every 256 names.
    base = pos = start + len(header)
    markers = []
    for i in range(count):
        if i % 256 == 0:
            markers.append(pos - base)
        require(pos < len(raw) and raw[pos], "bad compressed name")
        pos += 1 + raw[pos]
    pos = align(pos)
    require(raw.startswith(struct.pack(f"<{len(markers)}I", *markers), pos), "bad name markers")
    pos = tokens_start = align(pos + 4 * len(markers))
    tokens, offsets = [], []
    for _ in range(256):
        end = raw.find(b"\0", pos)
        require(end >= pos and pos - tokens_start <= 65535, "bad token")
        offsets.append(pos - tokens_start)
        tokens.append(raw[pos:end])
        pos = end + 1
    require(raw.startswith(struct.pack("<256H", *offsets), align(pos)), "bad token index")

    pos = base
    for value in addresses:
        end = pos + 1 + raw[pos]
        name = b"".join(tokens[i] for i in raw[pos + 1:end])[1:]  # skip symbol type
        pos = end
        yield name, value
