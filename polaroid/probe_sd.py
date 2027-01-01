#!/usr/bin/env python3
"""Build a private, sparse SD wait rehearsal from a verified diskless probe."""
import argparse
import os
import re
import struct
from pathlib import Path
import subprocess
import tempfile

from check_fdt_relocation import relocate
from check_mini_storage import populate_uboot, replay_stored
from check_radio import cells
from check_sd_routing import check_console
from check_sd_selector import checked_loader, headers
from recover_boot_regions import SLOT, STARTS
from check_stock import BLOCK, BOOT, PAGE, align, inspect, read_local, require
from fit_sd_image import check_sectors
from loader_cmdline import android_record, command
from pack_probe import ROOT, check_probe_kernel, reproduce, probe_tree, snapshot_payload
from qemu_early import check_sd_medium, regions
from qemu_handoff import IMAGE, request, run as decompress
from ram.build import build
from sd_boot import parameter_slots, verify_parameters
import sd_idblock
from stock_clocks import configure
from stock_relocation import exercise
from stock_slot_reads import BOOT_LBA


def unpack(image, tree, *, panel=False, snapshot=None, directory=None):
    kernel, _ = reproduce(image, BOOT, tree)
    check_probe_kernel(kernel, sd_wait=True, panel=panel, snapshot=bool(snapshot))
    size = inspect(image, BOOT, tree)[2]
    start = PAGE + align(len(kernel))
    ramdisk = image[start:start + size]
    expected = snapshot_payload(directory, snapshot) if snapshot else build(sd_wait=True, panel=panel)
    require(ramdisk == expected, "expected standalone no-reboot probe")
    return kernel, ramdisk


def check_wait_args(line):
    check_sd_medium(line)
    require(not any(w.strip('"').partition("=")[0] == "panic" for w in line.split()),
            "unexpected panic timeout override")
    words = [w for w in line.split() if w.partition("=")[0] in ("init", "rdinit", "mem", "initrd")]
    require(words == ["rdinit=/init", "mem=512M"], "unexpected probe init or RAM limit")


def check_handoff(path, base, size):
    check_console(path)
    line = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"], text=True)
    check_wait_args(line)
    for node in ("serial@20068000", "mmc@10214000", "mmc@10218000", "mmc@1021c000"):
        require(subprocess.check_output(["fdtget", path, "/" + node, "status"]).strip() == b"disabled",
                "unexpected UART2 or storage controller")
    trust = "/reserved-memory/optee@68400000"
    require(cells(path, trust, "reg") == (0x68400000, 0x1000000) and cells(path, trust, "no-map") == (),
            "lost trust reservation")
    for field, value in (("start", base), ("end", base + size)):
        require(cells(path, "/chosen", "linux,initrd-" + field) == (value,), "wrong probe ramdisk")


def observe(sock, syms, *, panel=False, clocks=(), snapshot=None):
    """Trace PID 1 in an isolated board VM, without substituting a virt DTB."""
    def read(addr, n):
        value = bytes.fromhex(request(sock, f"m{addr:x},{n:x}").decode())
        require(len(value) == n, "short VM read")
        return value

    def change(cmd, addr):
        require(request(sock, f"{cmd}1,{addr:x},4") == b"OK", "cannot change probe breakpoint")

    if clocks:
        from stock_clocks import CRU
        for offset, value in clocks:
            command = f"M{CRU + offset:x},4:" + struct.pack("<I", value).hex()
            require(request(sock, command) == b"OK", "cannot replay APLL write")
        for offset, expected in ((0, 0x304b), (4, 0x1441), (8, 0), (0x40, 0x1001),
                                 (0x44, 0x300), (0x48, 0x1113)):
            require(read(CRU + offset, 4) == struct.pack("<I", expected),
                    f"unexpected fallback CRU value at {offset:#x}")
        print("PASS simulated U-Boot PMIC fallback and APLL 600 MHz register readback")
    if snapshot in ("iomux", "irq"):
        # Synthetic mux inputs for this VM only, before Linux enables the MMU.
        # Include unrelated bits so exporting an entire bank cannot pass.
        if clocks:
            mux = (0xff7f, 0xefff, 0xf5d5, 0xff55)
            mux_report = b"MIDB147PCE51: IOMUX CMD=1 SPK=2 SD=0515 BT=0055\n"
        else:
            mux = (0xffbf, 0xcfff, 0xfaea, 0xffaa)
            mux_report = b"MIDB147PCE51: IOMUX CMD=2 SPK=0 SD=0a2a BT=00aa\n"
        offsets = (0xa8, 0xb4, 0xb8, 0xbc)
        if snapshot == "irq":
            offsets = (0xcc, 0xdc, 0x128, 0x130)
            if clocks:
                mux = (0xfff7, 0xffbf, 0xffff, 0xf7ff)
                mux_report = b"MIDB147PCE51: IOMUX PMIC=1,1 RTC=2,0\n"
            else:
                mux = (0xfff3, 0xff3f, 0xfdff, 0xffff)
                mux_report = b"MIDB147PCE51: IOMUX PMIC=0,0 RTC=0,1\n"
        for offset, value in zip(offsets, mux, strict=True):
            addr = 0x20008000 + offset
            command = f"M{addr:x},4:" + struct.pack("<I", 0xffff0000 | value).hex()
            require(request(sock, command) == b"OK", "cannot seed simulated GRF")
            require(read(addr, 4) == struct.pack("<I", value), f"GRF input mismatch at {offset:#x}")
    change("z", IMAGE)
    stages = ["init_IRQ", "time_init", "rest_init", "run_init_process"]
    keys = [*stages, "panic", "sys_reboot", "sys_pause", "sys_write", "sys_clock_nanosleep"]
    points = {syms[k]: k for k in keys}
    require(len(points) == len(keys), "ambiguous probe symbols")
    for addr in points:
        change("Z", addr)
    output = bytearray()
    sleeps = 0
    panel_fd = None
    panel_seek = False
    panel_marker = b"MIDB147PCE51: panel readback OK\n"
    if panel:
        points[syms["sys_lseek"]] = "sys_lseek"
    for _ in range(40):
        require(request(sock, "c", interrupt_after=10).startswith((b"T05", b"S05")), "probe stopped")
        regs = struct.unpack_from("<16I", bytes.fromhex(request(sock, "g").decode()))
        pc = regs[15]
        key = points.get(pc)
        if stages:
            require(key == stages.pop(0), "unexpected Linux startup path")
            if key == "init_IRQ":
                require(read(syms["panic_timeout"], 4) == bytes(4), "automatic panic restart enabled")
                print("PASS live panic_timeout=0 after loader arguments")
                require(regions(read, syms["memblock"] + 8) == [
                    (0x60000000, 0x68400000, 0), (0x68400000, 0x69400000, 4),
                    (0x69400000, 0x80000000, 0)], "expected 512 MiB with trust excluded")
            if key == "run_init_process":
                require(read(regs[0], 6) == b"/init\0", "unexpected PID 1")
            change("z", pc)
            continue
        if key == "sys_write":
            fd, address, length = regs[:3]
            if panel and length == 4096:
                # The guest can have no console descriptors, making fb0 fd 0.
                require(panel_fd is None and output.endswith(b"diskless SD wait entered\n"),
                        "unexpected panel write")
                panel_fd = fd
                change("z", pc)
                change("Z", syms["sys_lseek"])
                continue
            require(fd == 1 and 0 < length <= 128, f"unexpected diskless console write {fd=} {length=}")
            output.extend(read(address, length))
        elif key == "sys_lseek" and panel_fd is not None:
            require(regs[:3] == (panel_fd, 0, 0), "unexpected panel seek")
            panel_seek = True
            change("z", pc)
            change("Z", syms["sys_write"])
            continue
        else:
            require(key == "sys_clock_nanosleep", "probe failed before wait")
            report = output.removesuffix(panel_marker) if panel else output
            if snapshot:
                sample = mux_report if snapshot in ("iomux", "irq") else b"MIDB147PCE51: AXP192 unavailable\n"
                lines = b"MIDB147PCE51: snapshot module loaded\n" + sample
                require(report.endswith(lines + b"MIDB147PCE51: diskless SD wait entered\n"),
                        "unexpected diskless snapshot diagnostic")
                report = report.replace(lines, b"", 1)
            require(re.fullmatch(rb"MIDB147PCE51: ARM init entered\n7\.3\.9[^\n]*\n"
                                 rb"MemTotal:\s+[1-9]\d* kB\nMIDB147PCE51: PID1 ready\n"
                                 rb"MIDB147PCE51: binderfs protocol 8 x3 ready\n"
                                 rb"MIDB147PCE51: diskless SD wait entered\n", report),
                    "missing PID 1 or Binder report")
            require(regs[:2] == (1, 0) and read(regs[2], 16) == struct.pack("<QQ", 1, 0),
                    "unexpected wait interval")
            sleeps += 1
            if sleeps >= 3 and panel and panel_seek and output.endswith(panel_marker):
                from probe_panel import check_scanout
                check_scanout(sock, read)
                return
            require(sleeps < 6, "panel readback unavailable")
            if sleeps == 3 and not panel:
                if snapshot in ("iomux", "irq"):
                    print("PASS simulated masked GRF readout", mux_report.decode().strip())
                print("PASS 512 MiB with trust excluded, PID 1, Binder x3 and three wait calls")
                return
        change("z", pc)
        require(request(sock, "s").startswith((b"T05", b"S05")), "cannot resume probe")
        change("Z", pc)
    raise ValueError("missing repeated probe waits")


def validated_probe(build_dir, probe, parm, *, panel=False, snapshot=None):
    tree = probe_tree(build_dir, panel=panel, snapshot=snapshot)
    image = read_local(probe, BOOT)
    kernel, ramdisk = unpack(image, tree, panel=panel, snapshot=snapshot, directory=build_dir)
    require(kernel == read_local(build_dir / "arch/arm/boot/zImage", BOOT), "probe kernel mismatch")
    return tree, image, kernel, ramdisk, android_record(read_local(parm, 4096))


def check_slots(disk, image, record):
    # verify_parameters checks for an empty loader area before assembly.
    # A finished card already contains the ID block and U-Boot.
    from sd_boot import stock_layout
    disk.seek(8064 * BLOCK)
    require(disk.read(8192) == bytes(8192), "unexpected final SD metadata")
    disk.seek(STARTS[0] * BLOCK)
    checked_loader(disk.read(4 * SLOT))
    require(stock_layout(record).boot == BOOT_LBA * BLOCK, "unexpected boot offset")
    for offset in parameter_slots():
        disk.seek(offset)
        require(disk.read(len(record)) == record, "probe parameter copy mismatch")
    disk.seek(BOOT_LBA * BLOCK)
    require(disk.read(BOOT) == image.ljust(BOOT, bytes(1)), "unexpected boot slot")


def assemble(args, tmp):
    check_sectors(args.sectors)
    panel = getattr(args, "panel", False)
    snapshot = getattr(args, "snapshot", None)
    tree, image, kernel, ramdisk, record = validated_probe(
        args.build, args.probe, args.parm, panel=panel, snapshot=snapshot)
    clocks = ()
    if getattr(args, "pmic_fallback", False):
        from stock_pmic import fallback
        clocks = fallback(args.selector, tree)
    block = sd_idblock.build(args.source, args.package)
    card = tmp / "probe.raw"
    with card.open("x+b") as disk:
        os.fchmod(disk.fileno(), 0o600)
        disk.truncate(args.sectors * BLOCK)
        for offset in parameter_slots():
            disk.seek(offset)
            disk.write(record)
        require(verify_parameters(disk, record).boot == BOOT_LBA * BLOCK, "unexpected boot offset")
        disk.seek(64 * BLOCK)
        disk.write(headers()[2])
        expected = populate_uboot(disk, args.selector, args.inputs, idblock=block)
        disk.seek(BOOT_LBA * BLOCK)
        disk.write(image)
    card.chmod(0o400)
    sessions = []

    def reset(cpu, code):
        configure(cpu)
        sessions.append(exercise(cpu, code, 0x33313043, single_bank=True, live_mini=True))

    with card.open("rb") as disk:
        check_slots(disk, image, record)
        loader = replay_stored(disk, args.inputs, expected, on_reset=reset, on_fallback=reset)
    require(len(sessions) == 2, "missing normal or fallback MiniLoader reset")
    results = []
    for vm in sessions:
        jumps = []
        result = relocate(loader, tree, ramdisk_size=len(ramdisk), prepare=lambda fdt: fdt,
                          parameter=command(record, original=False), storage=(0x40000, 1),
                          single_bank=True, on_entry=jumps.append, relocated=(vm, kernel, ramdisk),
                          sd_image=card, selector_record=True)
        require(jumps == [(0, 3066, 0x65600000, 0x6594eb34, 0x62000000)] and
                result[:2] == (0x65600000, 0x65bf0000), "unexpected Linux entry")
        results.append(result)
    require(results[0] == results[1], "SD fallback changed the probe handoff")
    r2, base, blob = results[0]
    handoff = tmp / "handoff.dtb"
    handoff.write_bytes(blob)
    check_handoff(handoff, base, len(ramdisk))
    if snapshot:
        from check_snapshot import check_snapshot
        check_snapshot(handoff, iomux=snapshot in ("iomux", "irq"))
    if panel:
        from sd_panel import check_panel
        check_panel(handoff)
    raw = read_local(args.build / "arch/arm/boot/Image", 32 << 20)
    syms = {row[2]: int(row[0], 16) for line in (args.build / "System.map").read_text().splitlines()
            if len(row := line.split()) == 3}
    decompress(jumps[0][4], kernel, r2, raw, blob, external_ramdisk=(base, ramdisk),
               memory_mib=1536, loader_regs=jumps[0], alias_qemu=args.alias_qemu,
               gic_alias=True, diskless_board=True, cntfrq=24000000,
               after_image=lambda sock: observe(sock, syms, panel=panel, clocks=clocks, snapshot=snapshot))
    return card


def save(args):
    parent = args.output.parent.resolve(strict=True)
    require(not parent.is_relative_to(ROOT), "choose a private directory outside the repository")
    require(not args.output.exists() and not args.output.is_symlink(), "expected new file")
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        card = assemble(args, Path(tmp))
        os.link(card, parent / args.output.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", choices=("radio", "camera", "iomux", "irq"), help="require the isolated GRF or AXP192 wait archive")
    parser.add_argument("--panel", action="store_true", help="verify the LVDS diagnostic framebuffer")
    parser.add_argument("--pmic-fallback", action="store_true",
                        help="simulate U-Boot PMIC selection and apply its APLL writes to QEMU")
    parser.add_argument("--alias-qemu", type=Path, required=True)
    parser.add_argument("--sectors", type=int, required=True)
    for name in ("build", "probe", "parm", "selector", "inputs", "source", "package", "output"):
        parser.add_argument(name, type=Path)
    save(parser.parse_args())
    print("PASS matching simulated SD wait handoffs. BootROM and physical recovery untested.")
