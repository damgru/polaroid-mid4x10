"""Bind a private SD probe ramdisk to its boot partition before Android mounts anything."""
from pathlib import Path
import subprocess
import tempfile
from uuid import UUID

from check_stock import require
from ram import secure_guest

SOURCE = Path(__file__).parent / "ram/sd_guard.c"
ACCEPT = b"MID4X10: SD guard accepted"
REJECT = b"MID4X10: SD guard rejected"


def build(uid):
    parsed = UUID(uid)
    require(str(parsed) == uid and parsed.int, "expected a canonical nonzero SD boot UUID")
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "init"
        subprocess.run(["clang", "--target=armv7a-linux-gnueabi", "-marm", "-mfloat-abi=soft",
                        "-ffreestanding", "-fno-stack-protector", "-fno-pie", "-nostdlib", "-static",
                        "-fuse-ld=lld", "-Wl,--build-id=none,-s,-z,max-page-size=4096",
                        "-Oz", "-Wall", "-Wextra", "-Werror", f'-DSD_BOOT_UUID="{uid}"',
                        SOURCE, "-o", binary], check=True)
        return binary.read_bytes()


def verify(log, *, accepted, wrong_uuid=False):
    medium = b"sd" if accepted or wrong_uuid else b"emmc"
    commands = [line.split(b"Kernel command line: ", 1)[1] for line in log.splitlines()
                if b"Kernel command line: " in line]
    require(len(commands) == 1 and [arg for arg in commands[0].split()
                                    if arg.partition(b"=")[0] == b"storagemedia"] == [b"storagemedia=" + medium],
            "missing SD guard medium evidence")
    marker, wrong = (ACCEPT, REJECT) if accepted else (REJECT, ACCEPT)
    require(log.count(marker) == 1 and wrong not in log and log.index(commands[0]) < log.index(marker),
            "unexpected SD guard result")
    before = log.partition(marker)[0] if accepted else log
    require(not any(item in before for item in (b"init: init first stage", b"EXT4-fs (mmcblk",
                                               b"init: Loaded kernel module", b"init: Switching root")),
            "Android initialization or mount before SD guard")
    if accepted:
        require(b"init: Switching root" in log, "SD guard did not hand off to Android")


def check_rejection(tmp, work, build_dir, card, path, blob):
    from sd_boot import mismatched_card

    # Change one input per negative control. Keep the same card and use
    # QEMU's disposable disk overlay in all three boots.
    original = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"], text=True).strip()
    require(original.split().count("storagemedia=sd") == 1, "expected SD arguments")
    swapped, _ = mismatched_card(blob)
    require(len(swapped) == len(blob), "changed initramfs bounds")
    for wrong_uuid in (False, True):
        negative = tmp / ("wrong-uuid" if wrong_uuid else "wrong-medium")
        negative.mkdir()
        tree = negative / "negative.dtb"
        tree.write_bytes(path.read_bytes())
        args = original
        if not wrong_uuid:
            args = original.replace("storagemedia=sd", "storagemedia=emmc")
            subprocess.run(["fdtput", "-ts", tree, "/chosen", "bootargs", args], check=True)
        ram = negative / "ram.gz"
        ram.write_bytes(swapped if wrong_uuid else blob)
        log, _ = secure_guest.boot(negative, work, build_dir / "arch/arm/boot/zImage", ram, args,
                                   card=card, timeout=60, rng=True, split_monitor=True,
                                   relocated_tree=tree.read_bytes(),
                                   stop=lambda data: REJECT in data or ACCEPT in data or b"Kernel panic" in data)
        verify(log, accepted=False, wrong_uuid=wrong_uuid)
    print("PASS SD guard rejected an eMMC handoff and a one-bit boot UUID mismatch separately")
