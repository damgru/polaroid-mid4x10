"""Create a temporary GPT microSD image for QEMU, without accessing host devices."""
import json
from pathlib import Path
import shutil
import subprocess
from uuid import UUID

SECTOR = 512
MIB = 1024**2
BOOT_START = 8 * MIB
SYSTEM_START = 24 * MIB
FSTAB = b"/dev/block/by-name/system /system ext4 ro,noatime,noload wait,first_stage_mount\n"


def make_card(tmp, system):
    """Leave a blank boot slot for device discovery. QEMU supplies the kernel."""
    if system.is_symlink() or not system.is_file():
        raise ValueError("Expected a regular raw test system image")
    size = system.stat().st_size
    if not 0 < size <= 2 * 1024**3 or size % 4096:
        raise ValueError("Expected a block-aligned ext4 image up to 2 GiB")
    capacity = 1 << (SYSTEM_START + size + MIB - 1).bit_length()
    card = Path(tmp) / "sd.raw"
    with card.open("xb") as out:
        out.truncate(capacity)
    # Separate the kernel's boot partition identity from the system volume name.
    spec = (f"label: gpt\nunit: sectors\n\n"
            f"start={BOOT_START // SECTOR},size={(SYSTEM_START - BOOT_START) // SECTOR},name=boot\n"
            f"start={SYSTEM_START // SECTOR},size={size // SECTOR},name=system\n")
    subprocess.run(["sfdisk", "--no-reread", "--no-tell-kernel", "--wipe", "never",
                    "--wipe-partitions", "never", card], check=True, text=True,
                   input=spec, stdout=subprocess.PIPE)
    table = json.loads(subprocess.check_output(["sfdisk", "--json", card]))["partitiontable"]
    boot, root = table["partitions"]
    if (table["label"] != "gpt" or table["sectorsize"] != SECTOR or
            boot["name"] != "boot" or root["name"] != "system" or
            boot["start"] * SECTOR != BOOT_START or
            (boot["start"] + boot["size"]) * SECTOR != SYSTEM_START or
            root["start"] * SECTOR != SYSTEM_START or root["size"] * SECTOR != size):
        raise ValueError("Unexpected microSD partition geometry")
    with card.open("r+b") as out, system.open("rb") as source:
        out.seek(SYSTEM_START)
        shutil.copyfileobj(source, out, MIB)
        if out.tell() != SYSTEM_START + size:
            raise ValueError("System image changed during copy")
    subprocess.run(["sfdisk", "--verify", card], check=True, stdout=subprocess.PIPE)
    return card, str(UUID(boot["uuid"]))
