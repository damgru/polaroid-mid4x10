"""Create a temporary GPT microSD image for QEMU, without accessing host devices."""
from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID

SECTOR = 512
MIB = 1024**2
BOOT_START = 8 * MIB
SYSTEM_START = 24 * MIB
BOARD = Path(__file__).resolve().parents[1] / "android/mid4x10"
FSTAB = (BOARD / "fstab.mid4x10").read_bytes()
DATA_SIZE = 32 * MIB


@dataclass(frozen=True)
class Layout:
    boot: int
    boot_size: int
    system: int
    system_size: int
    data: int


def make_card(tmp, system, *, layout=None):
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
    capacity = 1 << (layout.data + DATA_SIZE + MIB - 1).bit_length()
    card = Path(tmp) / "sd.raw"
    with card.open("xb") as out:
        out.truncate(capacity)
    # Separate the kernel's boot partition identity from the system volume name.
    extents = [("boot", layout.boot, layout.boot_size),
               ("system", layout.system, layout.system_size),
               ("mid4x10-data", layout.data, DATA_SIZE)]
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
        shutil.copyfileobj(source, out, MIB)
        if out.tell() != layout.system + size:
            raise ValueError("System image changed during copy")
    # Format a new regular file, never a partition on the host.
    with tempfile.TemporaryDirectory(dir=tmp) as scratch:
        raw = Path(scratch) / "data.raw"
        subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-L", "mid4x10-data",
                        "-E", "root_owner=0:0", raw, str(DATA_SIZE // 4096)], check=True)
        with card.open("r+b") as out, raw.open("rb") as source:
            out.seek(layout.data)
            shutil.copyfileobj(source, out, MIB)
    subprocess.run(["sfdisk", "--verify", card], check=True, stdout=subprocess.PIPE)
    return card, str(UUID(table["partitions"][0]["uuid"]))


def verify_writes(original, guest):
    """Check the disposable copy after shutdown, without mounting any host filesystem."""
    table = json.loads(subprocess.check_output(["sfdisk", "--json", original]))["partitiontable"]
    data = table["partitions"][2]
    if data["name"] != "mid4x10-data" or data["size"] * SECTOR != DATA_SIZE:
        raise ValueError("Unexpected data partition")
    start = data["start"] * SECTOR
    end = original.stat().st_size
    if end != guest.stat().st_size or start + DATA_SIZE > end:
        raise ValueError("Unexpected card length")
    with original.open("rb") as before, guest.open("rb") as after:
        for offset in range(0, start, MIB):
            size = min(start - offset, MIB)
            if before.read(size) != after.read(size):
                raise ValueError("Guest modified GPT, boot or system")
        before.seek(DATA_SIZE, 1)
        payload = after.read(DATA_SIZE)
        for offset in range(start + DATA_SIZE, end, MIB):
            if before.read(MIB) != after.read(MIB):
                raise ValueError("Guest wrote beyond data")
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "result.ext4"
        raw.write_bytes(payload)
        subprocess.run(["e2fsck", "-fn", raw], check=True, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT)
        marker = subprocess.check_output(["debugfs", "-R", "cat /system/mid4x10-test", raw],
                                         stderr=subprocess.PIPE)
        if marker != b"sd-ok":
            raise ValueError("Android data write did not persist")
