"""Private named firmware extraction from the matched Polaroid kernel."""
import hashlib
import os
from pathlib import Path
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
