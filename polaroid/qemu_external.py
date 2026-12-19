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
R2 = (0x68008000, 0x67E00000)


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
    pattern = random.Random(3126).randbytes(2762 * 512)
    for r2 in R2:
        run(ENTRY, kernel, r2, image, tree, external_ramdisk=(INITRD, pattern))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    external(parser.parse_args().build)
    print("Both external FDT assumptions verified on one emulated CPU. No physical boot tested.")
