"""Create a temporary GPT microSD image for QEMU, without accessing host devices."""
from dataclasses import dataclass
import errno
import json
import os
from pathlib import Path
import subprocess
import tempfile
from uuid import UUID

SECTOR = 512
MIB = 1024**2
BOOT_START = 8 * MIB
SYSTEM_START = 24 * MIB
BOARD = Path(__file__).resolve().parents[1] / "android/mid4x10"
PRODUCT_FSTAB = (BOARD / "fstab.mid4x10").read_bytes()
# Existing standalone probes use three partitions and have no /metadata.
FSTAB = b"".join(line for line in PRODUCT_FSTAB.splitlines(keepends=True)
                 if not line.startswith(b"/dev/block/by-name/mid4x10-meta "))
META_SIZE = 64 * MIB
DATA_SIZE = 32 * MIB


@dataclass(frozen=True)
class Layout:
    boot: int
    boot_size: int
    system: int
    system_size: int
    data: int


def copy_sparse(source, dest, length):
    """Copy into a fresh zero-filled extent with bounded memory."""
    end = source.tell() + length
    if end > os.fstat(source.fileno()).st_size:
        raise ValueError("Short image read")
    # Skip unallocated ranges of large guest disks. Keep the zero scan for
    # allocated zeroes and for filesystems without sparse seek support.
    while length and hasattr(os, "SEEK_DATA") and hasattr(os, "SEEK_HOLE"):
        pos = source.tell()
        start = None
        try:
            start = min(source.seek(pos, os.SEEK_DATA), end)
            limit = end if start == end else min(source.seek(start, os.SEEK_HOLE), end)
        except OSError as error:
            source.seek(pos)
            if start is None and error.errno == errno.ENXIO and os.fstat(source.fileno()).st_size >= end:
                source.seek(end)
                dest.seek(length, 1)
                return
            if error.errno in (errno.EINVAL, errno.ENOTSUP, errno.ENOSYS):
                break
            raise
        if start < pos or (start != end and limit <= start):
            raise ValueError("Invalid image extent")
        dest.seek(start - pos, 1)
        source.seek(start)
        _copy_blocks(source, dest, limit - start)
        length = end - limit
    if length:
        _copy_blocks(source, dest, length)


def _copy_blocks(source, dest, length):
    zero = bytes(MIB)
    while length:
        count = min(length, MIB)
        block = source.read(count)
        if len(block) != count:
            raise ValueError("Short image read")
        if block == zero[:count]:
            dest.seek(count, 1)
        else:
            dest.write(block)
        length -= count


def _label_metadata_root(meta):
    # Mounting hides the label of /metadata on the system image. ueventd
    # needs to traverse the mounted root before post-fs restorecon runs.
    expected = b"u:object_r:metadata_file:s0\0"
    with (meta.parent / "label").open("xb") as label:
        label.write(expected)
    subprocess.run(["debugfs", "-w", "-R", "ea_set -f label / security.selinux", meta.name],
                   cwd=meta.parent, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    # debugfs can exit successfully even if an individual command failed.
    actual = subprocess.check_output(["debugfs", "-R", "ea_get -f /dev/stdout / security.selinux", meta],
                                     stderr=subprocess.PIPE)
    if actual != expected:
        raise ValueError("Invalid SELinux label on metadata root")


def make_card(tmp, system, *, layout=None, data_size=DATA_SIZE, quota=True, metadata=False, compact=False):
    """Leave a blank boot slot for device discovery. QEMU supplies the kernel."""
    if system.is_symlink() or not system.is_file():
        raise ValueError("Expected a regular raw test system image")
    size = system.stat().st_size
    if not 0 < size <= 2 * 1024**3 or size % 4096:
        raise ValueError("Expected a block-aligned ext4 image up to 2 GiB")
    if layout is None:
        layout = Layout(BOOT_START, SYSTEM_START - BOOT_START, SYSTEM_START, size, SYSTEM_START + size)
    if not (MIB <= layout.boot and layout.boot_size > 0 and
            layout.boot + layout.boot_size <= layout.system and size <= layout.system_size and
            layout.system + layout.system_size <= layout.data <= 3 * 1024**3):
        raise ValueError("Invalid or overlapping SD extents")
    if not DATA_SIZE <= data_size <= 4096 * MIB or data_size % MIB:
        raise ValueError("Expected 32 to 4096 whole MiB of external data")
    meta_start = layout.data + data_size
    minimum = meta_start + (META_SIZE if metadata else 0) + MIB
    capacity = minimum if compact else 1 << (minimum - 1).bit_length()
    card = Path(tmp) / "sd.raw"
    with card.open("xb") as out:
        out.truncate(capacity)
    # Separate the kernel's boot partition identity from the system volume name.
    extents = [("boot", layout.boot, layout.boot_size),
               ("system", layout.system, layout.system_size),
               ("mid4x10-data", layout.data, data_size)]
    if metadata:
        extents.append(("mid4x10-meta", meta_start, META_SIZE))
    spec = "label: gpt\nunit: sectors\n\n" + "".join(
        f"start={start // SECTOR},size={length // SECTOR},name={name}\n"
        for name, start, length in extents)
    subprocess.run(["sfdisk", "--no-reread", "--no-tell-kernel", "--wipe", "never",
                    "--wipe-partitions", "never", card], check=True, text=True,
                   input=spec, stdout=subprocess.PIPE)
    table = json.loads(subprocess.check_output(["sfdisk", "--json", card]))["partitiontable"]
    actual = [(part["name"], part["start"] * SECTOR, part["size"] * SECTOR)
              for part in table["partitions"]]
    if table["label"] != "gpt" or table["sectorsize"] != SECTOR or actual != extents:
        raise ValueError("Unexpected microSD partition geometry")
    with card.open("r+b") as out, system.open("rb") as source:
        out.seek(layout.system)
        copy_sparse(source, out, size)
        if source.read(1):
            raise ValueError("System image changed during copy")
    # Format a new regular file, never a partition on the host.
    with tempfile.TemporaryDirectory(dir=tmp) as scratch:
        raw = Path(scratch) / "data.raw"
        # Android fs_mgr otherwise tries to change the superblock via tune2fs.
        features = ["-O", "quota,project,verity" if quota else "verity"]
        options = "root_owner=0:0" + (",quotatype=usrquota:grpquota:prjquota" if quota else "")
        subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-L", "mid4x10-data",
                        *features, "-E", options, raw, str(data_size // 4096)], check=True)
        with card.open("r+b") as out, raw.open("rb") as source:
            out.seek(layout.data)
            copy_sparse(source, out, data_size)
        if metadata:
            meta = Path(scratch) / "meta.raw"
            subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-L", "mid4x10-meta",
                            "-E", "root_owner=0:0", meta, str(META_SIZE // 4096)], check=True)
            _label_metadata_root(meta)
            with card.open("r+b") as out, meta.open("rb") as source:
                out.seek(meta_start)
                copy_sparse(source, out, META_SIZE)
    subprocess.run(["sfdisk", "--verify", card], check=True, stdout=subprocess.PIPE)
    return card, str(UUID(table["partitions"][0]["uuid"]))


def verify_writes(original, guest, *, data_size=DATA_SIZE, readback=False, fuse=False, art=False, sqlite=False):
    """Check the disposable copy after shutdown, without mounting any host filesystem."""
    table = json.loads(subprocess.check_output(["sfdisk", "--json", original]))["partitiontable"]
    data = table["partitions"][2]
    if data["name"] != "mid4x10-data" or data["size"] * SECTOR != data_size:
        raise ValueError("Unexpected data partition")
    start = data["start"] * SECTOR
    end = original.stat().st_size
    if end != guest.stat().st_size or start + data_size > end:
        raise ValueError("Unexpected card length")
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "result.ext4"
        with original.open("rb") as before, guest.open("rb") as after:
            for offset in range(0, start, MIB):
                size = min(start - offset, MIB)
                if before.read(size) != after.read(size):
                    raise ValueError("Guest modified GPT, boot or system")
            before.seek(data_size, 1)
            with raw.open("xb") as dest:
                dest.truncate(data_size)
                copy_sparse(after, dest, data_size)
            for offset in range(start + data_size, end, MIB):
                if before.read(MIB) != after.read(MIB):
                    raise ValueError("Guest wrote beyond data")
        subprocess.run(["e2fsck", "-fn", raw], check=True, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT)
        marker = subprocess.check_output(["debugfs", "-R", "cat /system/mid4x10-test", raw],
                                         stderr=subprocess.PIPE)
        if marker != (b"sd-next" if readback else b"sd-ok"):
            raise ValueError("Android data write did not persist")
        previous = subprocess.check_output(["debugfs", "-R", "cat /system/mid4x10-previous", raw],
                                           stderr=subprocess.PIPE)
        if previous != (b"sd-ok" if readback else b""):
            raise ValueError("Unexpected Android data from the previous boot")
        if fuse:
            media = subprocess.check_output(["debugfs", "-R", "cat /media/0/mid4x10.bin", raw],
                                            stderr=subprocess.PIPE)
            expected = bytearray((i * 13 + i // 256) & 255 for i in range(131101))
            if readback:
                expected[0] ^= 0xff
            if media != expected:
                raise ValueError("Unexpected FUSE backing file after shutdown")
        if art:
            actual = subprocess.check_output(["debugfs", "-R", "cat /local/tmp/art-test.bin", raw],
                                             stderr=subprocess.PIPE)
            expected = bytearray(16384)
            expected[::64] = bytes((2047 + i) % 256 for i in range(256))
            if readback:
                expected[0] ^= 0xff
            if actual != expected:
                raise ValueError("Unexpected ART file after shutdown")
        if sqlite:
            def read_database(suffix):
                return subprocess.check_output(["debugfs", "-R", "cat /local/tmp/mid4x10.db" + suffix, raw],
                                               stderr=subprocess.PIPE)
            verify_database(read_database(""), read_database("-wal"), readback)


def verify_database(database, wal, readback):
    import sqlite3
    from contextlib import closing

    if not database.startswith(b"SQLite format 3\0") or (not wal) != readback:
        raise ValueError("Unexpected SQLite database or WAL state after shutdown")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sample.db"
        path.write_bytes(database)
        if wal:
            # Exclude stale values from an earlier checkpoint. The committed
            # first-boot value must come from the WAL alone.
            with closing(sqlite3.connect(path.as_uri() + "?immutable=1", uri=True)) as db:
                if db.execute("SELECT name FROM sqlite_master WHERE name='sample'").fetchall():
                    raise ValueError("SQLite fixture unexpectedly checkpointed")
            (path.parent / "sample.db-wal").write_bytes(wal)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite integrity check failed")
            if db.execute("SELECT value FROM sample").fetchall() != [(43 if readback else 42,)]:
                raise ValueError("Wrong SQLite value after guest shutdown")
