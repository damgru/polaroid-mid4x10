"""Create a temporary GPT microSD image for QEMU, without accessing host devices."""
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


def make_card(tmp, system):
    """Leave a blank boot slot for device discovery. QEMU supplies the kernel."""
    if system.is_symlink() or not system.is_file():
        raise ValueError("Expected a regular raw test system image")
    size = system.stat().st_size
    if not 0 < size <= 2 * 1024**3 or size % 4096:
        raise ValueError("Expected a block-aligned ext4 image up to 2 GiB")
    capacity = 1 << (SYSTEM_START + size + DATA_SIZE + MIB - 1).bit_length()
    card = Path(tmp) / "sd.raw"
    with card.open("xb") as out:
        out.truncate(capacity)
    # Separate the kernel's boot partition identity from the system volume name.
    spec = (f"label: gpt\nunit: sectors\n\n"
            f"start={BOOT_START // SECTOR},size={(SYSTEM_START - BOOT_START) // SECTOR},name=boot\n"
            f"start={SYSTEM_START // SECTOR},size={size // SECTOR},name=system\n"
            f"start={(SYSTEM_START + size) // SECTOR},size={DATA_SIZE // SECTOR},name=mid4x10-data\n")
    subprocess.run(["sfdisk", "--no-reread", "--no-tell-kernel", "--wipe", "never",
                    "--wipe-partitions", "never", card], check=True, text=True,
                   input=spec, stdout=subprocess.PIPE)
    table = json.loads(subprocess.check_output(["sfdisk", "--json", card]))["partitiontable"]
    boot, root, data = table["partitions"]
    if (table["label"] != "gpt" or table["sectorsize"] != SECTOR or
            boot["name"] != "boot" or root["name"] != "system" or
            boot["start"] * SECTOR != BOOT_START or
            (boot["start"] + boot["size"]) * SECTOR != SYSTEM_START or
            root["start"] * SECTOR != SYSTEM_START or root["size"] * SECTOR != size or
            data["name"] != "mid4x10-data" or data["start"] * SECTOR != SYSTEM_START + size or
            data["size"] * SECTOR != DATA_SIZE):
        raise ValueError("Unexpected microSD partition geometry")
    with card.open("r+b") as out, system.open("rb") as source:
        out.seek(SYSTEM_START)
        shutil.copyfileobj(source, out, MIB)
        if out.tell() != SYSTEM_START + size:
            raise ValueError("System image changed during copy")
    # Format a new regular file, never a partition on the host.
    with tempfile.TemporaryDirectory(dir=tmp) as scratch:
        raw = Path(scratch) / "data.raw"
        subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-L", "mid4x10-data",
                        "-E", "root_owner=0:0", raw, str(DATA_SIZE // 4096)], check=True)
        with card.open("r+b") as out, raw.open("rb") as source:
            out.seek(SYSTEM_START + size)
            shutil.copyfileobj(source, out, MIB)
    subprocess.run(["sfdisk", "--verify", card], check=True, stdout=subprocess.PIPE)
    return card, str(UUID(boot["uuid"]))


def verify_writes(original, guest):
    """Check the disposable copy after shutdown, without mounting any host filesystem."""
    table = json.loads(subprocess.check_output(["sfdisk", "--json", original]))["partitiontable"]
    data = table["partitions"][2]
    if data["name"] != "mid4x10-data" or data["size"] * SECTOR != DATA_SIZE:
        raise ValueError("Unexpected data partition")
    start = data["start"] * SECTOR
    with original.open("rb") as before, guest.open("rb") as after:
        for offset in range(0, start, MIB):
            size = min(start - offset, MIB)
            if before.read(size) != after.read(size):
                raise ValueError("Guest modified GPT, boot or system")
        before.seek(DATA_SIZE, 1)
        payload = after.read(DATA_SIZE)
        if before.read() != after.read():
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
