"""Simulate a partial restore to a fresh sparse file. No device or persistent output."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from audit_system import SYSTEM_BYTES, scan
from check_stock import BLOCK, BOOT, RECOVERY, read_local, require
from pack_probe import ROOT, reproduce
from recover_boot_regions import NAMES, STARTS, audit, check_layout, checked_payload
from recover_stock_apps import classify, debugfs

# Group 0 inode table at block 51, 256 bytes per inode. Only i_size_lo changes.
SIZE_FIELD = 51 * 4096 + 6 * 256 + 4
ORIGINAL = 197189632
CORRECTED = 201396224


def repair_inode(header):
    require(len(header) == 1024**2, "short system header")
    require(struct.unpack_from("<I", header, SIZE_FIELD)[0] == ORIGINAL, "unexpected inode 7 size")
    return header[:SIZE_FIELD] + struct.pack("<I", CORRECTED) + header[SIZE_FIELD + 4:]


def partition_args(parameter):
    layout = check_layout(checked_payload(parameter, b"PARM"))
    parts = []
    for name in NAMES:
        offset, size = layout[name]
        parts.append(f"{size or '-'}@{offset}({name.decode()})ro")
    return "blkdevparts=vda:" + ",".join(parts)


def digest(stream, size):
    h = hashlib.sha256()
    while size:
        data = stream.read(min(size, 1024**2))
        require(data, "short readback")
        h.update(data)
        size -= len(data)
    return h.digest()


def stage_system(image, stage):
    require(image.is_file() and image.stat().st_size == SYSTEM_BYTES, "expected 2 GiB system")
    with image.open("rb") as source, stage.open("xb") as target:
        target.write(repair_inode(source.read(1024**2)))
        shutil.copyfileobj(source, target, 1024**2)
    require(stage.stat().st_size == SYSTEM_BYTES, "invalid staged system length")
    require(b"located at block 51, offset 0x0600" in debugfs(stage, "imap <7>"), "inode 7 moved")
    with stage.open("rb") as stream:
        _, markers = scan(stream)
    require(len(markers) == 212 and not classify(stage, markers), "unexpected system damage")
    result = subprocess.run(["e2fsck", "-fn", stage], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    require(result.returncode == 0, "disposable system failed read-only e2fsck")
    print("Resize inode corrected in temporary copy, e2fsck clean, 212 markers in free space")


@contextmanager
def rehearsal(image, captures, reference, tree):
    folder = image.resolve().parent
    require(ROOT != folder and ROOT not in folder.parents, "use a private directory outside the checkout")
    dtb = read_local(tree, BOOT)
    audit(captures, reference, dtb)
    cmdline = partition_args(read_local(reference / "param2.bin", 4096))
    boot = read_local(reference / "boot.img", BOOT)
    kernel, resource = reproduce(boot, BOOT, dtb)
    standalone = read_local(captures / "mmcblk0p4.raw", BOOT)
    require(checked_payload(standalone, b"KRNL") == kernel, "wrong standalone kernel")
    recovery = read_local(reference / "recovery.fixed", RECOVERY)
    require(reproduce(recovery, RECOVERY, dtb) == (kernel, resource), "wrong recovery")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / "system"
        disk = Path(tmp) / "guest.raw"
        stage_system(image, stage)
        # Exclude loader, misc, stale backup, partition tails and all user content.
        payloads = {3: resource, 4: standalone[:len(kernel)+12], 5: boot, 6: recovery}
        with disk.open("xb") as out:
            out.truncate(STARTS[-1] * BLOCK)
            for part, data in payloads.items():
                require(0 < len(data) <= (STARTS[part] - STARTS[part-1]) * BLOCK, "payload overflow")
                out.seek(STARTS[part-1] * BLOCK)
                out.write(data)
            out.seek(STARTS[10] * BLOCK)
            with stage.open("rb") as source:
                shutil.copyfileobj(source, out, 1024**2)
            require(out.tell() == STARTS[11] * BLOCK, "system boundary mismatch")
            out.flush()
            os.fsync(out.fileno())
        with disk.open("rb") as check, stage.open("rb") as source:
            for part, data in payloads.items():
                check.seek(STARTS[part-1] * BLOCK)
                require(check.read(len(data)) == data, "boot region readback mismatch")
            check.seek(STARTS[10] * BLOCK)
            require(digest(check, SYSTEM_BYTES) == digest(source, SYSTEM_BYTES), "system readback mismatch")
        print("Read back active resource, kernel, boot, recovery and system at stock sector offsets")
        yield disk, cmdline
