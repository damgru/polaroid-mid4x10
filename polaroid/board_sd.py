#!/usr/bin/env python3
"""Build a private RK3126 Android SD diagnostic. Never open a device for writing."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
from uuid import UUID

from check_appended import symbols
from check_boot_memory import check_build
from check_fdt_relocation import relocate
from check_radio import cells
from check_sd_parm import selection
from check_sd_routing import check_console, check_routing
from check_sd_selector import checked_loader, headers, load
from check_stock import BOOT, read_local, require
from loader_cmdline import android_record
from qemu_early import TRUST_BASE, TRUST_SIZE, android_entry, check_sd_medium, observe, verify_slot
from qemu_handoff import compare, run as decompress
from qemu_stock_reset import run
from ram.sd_card import MIB, PRODUCT_FSTAB
from ram.system_disk import first_stage
from recover_boot_regions import SLOT, STARTS
from sd_boot import pack_card, parameter_slots
from sd_guard import geometry, partition_table


def check_system(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size == 2 << 30,
            "expected a regular 2 GiB tablet system.raw")
    with path.open("rb") as stream:
        stream.seek(1024 + 56)
        require(stream.read(2) == b"\x53\xef", "expected raw ext4")
    subprocess.run(["e2fsck", "-fn", path.resolve()], check=True, stdout=subprocess.PIPE,
                   stderr=subprocess.STDOUT)

    def cat(name):
        return subprocess.check_output(["debugfs", "-R", "cat /system/" + name, path.resolve()],
                                       stderr=subprocess.PIPE)

    props = cat("build.prop").splitlines()
    for setting in (b"ro.product.system.device=mid4x10", b"ro.build.version.sdk=37",
                    b"ro.build.version.release=17"):
        prefix = setting.split(b"=")[0] + b"="
        require([line for line in props if line.startswith(prefix)] == [setting],
                "expected the MID4X10 Android 17 product")
    require(cat("etc/fstab.mid4x10") == PRODUCT_FSTAB, "system and ramdisk fstab differ")


def check_args(line, uid):
    check_sd_medium(line)
    require(str(UUID(uid)) == uid and UUID(uid).int, "invalid SD boot UUID")
    words = line.split()
    for arg in ("console=ttyGS0", "rdinit=/init", "maxcpus=0", "nr_cpus=1",
                "androidboot.hardware=mid4x10", "androidboot.boot_part_uuid=" + uid):
        require([w for w in words if w.partition("=")[0] == arg.partition("=")[0]] == [arg],
                "missing or conflicting board boot argument")
    require(not any(w.partition("=")[0] in ("mem", "initrd", "init", "androidboot.selinux",
                "androidboot.boot_device", "androidboot.bootdevice", "androidboot.boot_devices",
                "androidboot.storagemedia") for w in words), "unexpected boot override")


def check_tree(path, uid):
    check_routing(path, require_cd_gpio=True)
    check_console(path)
    require(subprocess.check_output(["fdtget", "-l", path, "/cpus"]).split() == [b"cpu@f00"] and
            cells(path, "/cpus/cpu@f00", "reg") == (0xf00,), "expected isolated board CPU0")
    line = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"], text=True)
    check_args(line, uid)
    require(cells(path, "/memory@60000000", "reg") ==
            (0x60000000, 0x08400000, 0x69400000, 0x36c00000), "unexpected DRAM banks")
    return line.rstrip("\n")


def store_uboot(disk, selector, inputs):
    """Populate only the existing U-Boot extent of a new private diagnostic."""
    from check_mini_storage import replay

    partition = read_local(selector, 4 * SLOT)
    expected = checked_loader(partition)
    disk.seek(64 * 512)
    record = disk.read(2048)
    require(record == headers()[2], "expected SD boot selector")
    disk.seek(8064 * 512)
    tail = disk.read(8192)
    require(tail == bytes(8192), "unexpected SD metadata")
    start = STARTS[0] * 512
    require(start + len(partition) == STARTS[1] * 512, "U-Boot extent mismatch")
    disk.seek(start)
    require(disk.read(len(partition)) == bytes(len(partition)), "occupied U-Boot extent")
    disk.seek(start)
    require(disk.write(partition) == len(partition), "short U-Boot write")
    disk.seek(start)
    require(disk.read(len(partition)) == partition, "U-Boot readback failed")
    for failed in range(5):
        payload = replay(inputs, record, tail=tail, card=disk, stored=True, failed=failed)
        require(payload == (expected if failed < 4 else bytes(len(expected))), "wrong SD payload")
        if failed == 0:
            first = payload
    print("PASS MiniLoader SD reads of four U-Boot copies and exhausted retry path")
    return first


def assemble(args, tmp):
    require(not args.store_uboot or args.selector_record, "stored U-Boot needs --selector-record")
    check_system(args.system)
    kernel, _ = check_build(args.build)
    init = read_local(args.product / "ramdisk/init", 8 * MIB)
    android_entry(init)
    record = tmp / "android.parm"
    record.write_bytes(android_record(read_local(args.parm, 4096)))
    options = argparse.Namespace(build=args.build, product=args.product, boot=args.boot,
                                 recovery=args.recovery, stock_dtb=args.stock_dtb, stock_layout=record,
                                 selector=args.selector, full_ram=True, firmware_banks=True,
                                 boot_cpu_only=True, bootconfig=True, metadata=True, data_mib=1536,
                                 sd_guard=True)
    card, zimage, blob, _ = pack_card(options, tmp, args.system, [],
                                        selector_record=args.selector_record)
    uid = str(UUID(partition_table(card)[0]["uuid"]))
    payload = first_stage(init, sd=True, metadata=True, sd_guard_uuid=uid, sd_extents=geometry(card))
    verify_slot(kernel, payload, uid, read_local(zimage, BOOT), blob)
    if args.store_uboot:
        with card.open("r+b") as disk:
            loader = store_uboot(disk, args.selector, args.store_uboot)
    else:
        loader = load(args.selector)
    with card.open("rb") as disk, args.system.open("rb") as raw:
        disk.seek(next(iter(parameter_slots())))
        parameter, storage = selection(loader, disk.read(128 * 512), stock=False,
                                       sd_disk=disk if args.selector_record else None)
        disk.seek(geometry(card)[2] * 512)
        for _ in range(2048):
            block = raw.read(MIB)
            require(len(block) == MIB and block == disk.read(MIB), "system partition readback failed")
    cpu = run(args.monitor, args.selector, relocate=True, sd_payload=loader)
    jumps = []
    # Keep the packed board tree unchanged before the firmware fixups.
    tree = (tmp / "sd.dtb").read_bytes()
    r2, base, result = relocate(loader, tree, move=False, ramdisk_size=len(blob),
                                prepare=lambda fdt: fdt, parameter=parameter, storage=storage,
                                excluded=(TRUST_BASE, TRUST_SIZE), on_entry=jumps.append,
                                relocated=(cpu, kernel, blob), sd_image=card, selector_record=args.selector_record)
    require(jumps == [(0, 3066, 0x65600000, 0x6594eb34, 0x62000000)] and
            (r2, base) == (0x65600000, 0x65bf0000), "unexpected board Linux entry")
    handoff = tmp / "handoff.dtb"
    handoff.write_bytes(result)
    line = check_tree(handoff, uid)
    for field, value in (("start", base), ("end", base + len(blob))):
        require(cells(handoff, "/chosen", "linux,initrd-" + field) == (value,), "wrong initrd extent")

    # No PCI, GIC, timer or console replacements. Stop before Linux
    # initializes the physical interrupt controller absent from QEMU.
    syms = symbols(args.build / "vmlinux")

    def before_irq(sock):
        observe(sock, syms, base, blob, False, mib=1024, uid=uid, trust_gap=True,
                fdt_reservation=(r2, len(result) - 128))
        compare(sock, syms["boot_command_line"], line.encode("ascii") + b"\0")

    image = read_local(args.build / "arch/arm/boot/Image", 32 * MIB)
    decompress(jumps[0][4], kernel, r2, image, result, external_ramdisk=(base, blob),
               memory_mib=1536, loader_regs=jumps[0], after_image=before_irq)
    return card


def build(args):
    output = args.output
    parent = output.parent.resolve(strict=True)
    require(parent.is_dir() and not parent.is_relative_to(Path(__file__).resolve().parents[1]),
            "choose a private directory outside the repository")
    require(not output.exists() and not output.is_symlink(), "expected a new private output")
    with tempfile.TemporaryDirectory(dir=parent) as directory:
        card = assemble(args, Path(directory))
        card.chmod(0o400)
        os.link(card, output)
    print("PASS private guarded SD layout and simulated board handoff. No early loader or hardware boot.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selector-record", action="store_true",
                        help="include the stock SD selector fixture in the private file, without an early loader")
    parser.add_argument("--store-uboot", type=Path, metavar="RKBIN_INPUTS",
                        help="include verified private U-Boot copies and replay the pinned MiniLoader reads")
    for name in ("build", "product", "system", "stock_dtb", "boot", "recovery",
                 "parm", "selector", "monitor", "output"):
        parser.add_argument(name, type=Path)
    build(parser.parse_args())
