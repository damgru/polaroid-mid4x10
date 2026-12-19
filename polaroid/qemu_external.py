"""Stop a multicore ARM build before Image entry, with hypothetical external FDT locations."""
import argparse
from pathlib import Path
import random
import struct
import subprocess

from check_boot_memory import check_build
from check_stock import BOOT, read_local, require
from qemu_handoff import run

ENTRY = 0x62000000
INITRD = 0x65BF0000
# Stock 128 MiB sizing cap, relocated stack ceiling minus bootrk's known frame.
STACK = 0x65737A20 - 640
BOOT_RD_SIZE = 2762 * 512


def modeled_layout(stack=STACK, *, move=False, tree_size=79866, ramdisk_size=BOOT_RD_SIZE):
    """Predict (r2, initrd) with no extra reservations in the free LMB interval."""
    require(0x63810000 < stack <= STACK and tree_size > 0 and ramdisk_size > 0,
            "invalid stack or input sizes")
    # Top 64 KiB below SP are reserved. initrd_high normally keeps the
    # ramdisk in place above SP. Otherwise relocate it below the guard.
    ceiling = stack - 65536
    ramdisk = INITRD
    if move:
        ramdisk = ceiling = (ceiling - ramdisk_size) & -4096
    fdt = (ceiling - tree_size - 12288) & -(2 << 20)
    require(fdt >= 0x63800000 and ramdisk + ramdisk_size <= 0x68000000,
            "outside modeled boot memory")
    return fdt, ramdisk


# Keep both earlier stress cases outside the predicted layout.
LAYOUTS = (modeled_layout(), modeled_layout(move=True), (0x68008000, INITRD), (0x67E00000, INITRD))


def external(build):
    kernel, _ = check_build(build)
    require("CONFIG_SMP=y" in (build / ".config").read_text().splitlines(), "expected SMP")
    dtb = build / "rk3126-midb147pce51-sd.dtb"
    tree = read_local(dtb, BOOT)
    require(tree[:8] == struct.pack(">II", 0xd00dfeed, len(tree)) and
            subprocess.check_output(["fdtget", "-ts", dtb, "/", "compatible"]).strip() ==
            b"polaroid,midb147pce51 rockchip,rk3126", "unexpected SD tree")
    image = read_local(build / "arch/arm/boot/Image", 0x2000000)
    # Stock boot ramdisk size rounded to a whole sector. No stock bytes.
    pattern = random.Random(3126).randbytes(BOOT_RD_SIZE)
    for r2, ramdisk in LAYOUTS:
        run(ENTRY, kernel, r2, image, tree, external_ramdisk=(ramdisk, pattern))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    external(parser.parse_args().build)
    print("External FDT assumptions verified on one emulated CPU. No physical boot tested.")
