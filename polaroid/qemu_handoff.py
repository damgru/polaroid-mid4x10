#!/usr/bin/env python3
"""Run the ARM decompressor under QEMU TCG. The CLI stops before Linux executes."""
import argparse
import os
from pathlib import Path
import re
import select
import socket
import struct
import subprocess
import tempfile
import time

from check_appended import check, handoff, symbols
from check_stock import BOOT, read_local, require

IMAGE = 0x60008000


def request(sock, command, *, interrupt_after=None):
    # Minimal GDB remote protocol, hex data only, acknowledgements enabled.
    packet = command.encode()
    sock.sendall(b"$" + packet + b"#%02x" % (sum(packet) & 255))
    require(sock.recv(1) == b"+", "GDB request failed")
    if interrupt_after is not None and not select.select([sock], [], [], interrupt_after)[0]:
        sock.sendall(b"\x03")  # GDB interrupt on the private QEMU socket
    require(sock.recv(1) == b"$", "GDB request failed")
    reply = bytearray()
    while b"#" not in reply or len(reply) < reply.index(b"#") + 3:
        chunk = sock.recv(8192)
        require(chunk and len(reply) < 8192, "truncated or oversized GDB response")
        reply.extend(chunk)
    data, checksum = bytes(reply).split(b"#", 1)
    require(checksum == b"%02x" % (sum(data) & 255), "wrong GDB checksum")
    sock.sendall(b"+")
    return data


def compare(sock, base, expected):
    for offset in range(0, len(expected), 1024):
        block = expected[offset:offset+1024]
        actual = request(sock, f"m{base+offset:x},{len(block):x}")
        require(actual == block.hex().encode(), f"memory differs at block {base+offset:#x}")


def check_rng_transfer(trace):
    # QEMU trace contains transfer counts only. No entropy data is collected.
    require(re.search(rb"virtio_rng_pushed rng [^\n:]+: [1-9]\d* bytes pushed", trace),
            "no positive virtio RNG transfer")


def connect_debugger(sock, vm, address):
    sock.settimeout(30)
    for _ in range(500):
        try:
            sock.connect(address)
            break
        except (FileNotFoundError, ConnectionRefusedError):
            require(vm.poll() is None, "QEMU failed during start")
            time.sleep(0.01)
    else:
        raise TimeoutError("no debugger socket")


def observe_monitor_entry(vm, address, loader_regs):
    """Observe the nonsecure guest without injecting registers through GDB."""
    with socket.socket(socket.AF_UNIX) as sock:
        connect_debugger(sock, vm, address)
        observe_linux(sock, loader_regs)


def observe_linux(sock, loader_regs, *, blx=False):
    points = (loader_regs[4], IMAGE)
    if blx:
        points = (loader_regs[3] - 4, *points)
    for pc in points:
        point = f"1,{pc:x},4"
        require(request(sock, "Z" + point) == b"OK", "cannot arm monitor breakpoint")
        require(request(sock, "c").startswith((b"T05", b"S05")), "no monitor breakpoint stop")
        regs = struct.unpack_from("<16I", bytes.fromhex(request(sock, "g").decode()))
        require(regs[15] == pc and regs[:3] == loader_regs[:3], f"wrong Linux inputs at {pc:#x}")
        if pc == loader_regs[3] - 4:
            require(regs[6] == loader_regs[4], "wrong bootrk BLX target")
        elif pc != IMAGE:
            require(regs[14] == loader_regs[3], "wrong bootrk return address")
        require(request(sock, "z" + point) == b"OK", "cannot remove monitor breakpoint")
    require(request(sock, "D") == b"OK", "cannot detach from monitor guest")
    print("PASS bootrk registers after OP-TEE and Linux inputs after decompression")


def set_entry(regs, entry, expected_r2, loader_regs):
    if loader_regs is None:
        struct.pack_into("<I", regs, 8, expected_r2)
        return
    require(loader_regs == (0, 3066, expected_r2, 0x60005b34, entry) or
            ((entry, expected_r2) == (0x62000000, 0x65600000) and
             loader_regs == (0, 3066, expected_r2, 0x6594eb34, entry)),
            "loader registers do not match Linux inputs")
    struct.pack_into("<3I", regs, 0, *loader_regs[:3])
    struct.pack_into("<2I", regs, 14 * 4, *loader_regs[3:])


def run(entry, payload, expected_r2, image, tree, *, external_ramdisk=None, after_image=None,
        loader_regs=None, alias_qemu=None, gic_alias=False, empty_slot=False, dw_card=None, dw_data_mib=1536,
        memory_mib=1024, cpus=1, cntfrq=None, synthetic_sd=None, virtio_rng=False, lvds=False,
        diskless_board=False, stock_timing=False, dw_dma=False, after_snapshot=None):
    require(after_snapshot is None or dw_card is not None, "snapshot check requires a DW card")
    require(not dw_dma or dw_card is not None, "DW DMA requires a card")
    require(loader_regs is None or external_ramdisk is not None, "loader handoff needs external DTB")
    require(cntfrq in (None, 24000000), "unsupported ARM counter rate")
    cpu = "cortex-a7" if cntfrq is None else f"cortex-a7,cntfrq={cntfrq}"
    require(cpus in (1, 2), "unsupported QEMU CPU count")
    require(memory_mib in (1024, 1536), "unsupported QEMU RAM size")
    # The SD backing file must be hard-linked, even when TMPDIR is tmpfs.
    # Keep the debugger socket short independently of the build directory.
    card = dw_card if dw_card is not None else synthetic_sd
    parent = None
    if card is not None and not card.is_symlink() and card.is_file():
        if card.stat().st_dev != Path(tempfile.gettempdir()).stat().st_dev:
            parent = card.absolute().parent
    with (tempfile.TemporaryDirectory(dir=parent) as tmp, tempfile.TemporaryDirectory(dir="/tmp") as debug,
          socket.socket(socket.AF_UNIX) as sock):
        address = str(Path(debug) / "stop")
        (Path(tmp) / "probe").write_bytes(payload)
        machine = "virt" if synthetic_sd is None else "virt,highmem=off"
        args = ["qemu-system-arm", "-M", machine, "-cpu", cpu, "-accel", "tcg",
                "-m", str(memory_mib), "-smp", str(cpus), "-nodefaults", "-display", "none",
                "-nic", "none", "-no-reboot", "-S", "-gdb", f"unix:{address},server=on,wait=off",
                "-device", f"loader,file=probe,force-raw=on,addr={entry:#x},cpu-num=0"]
        if virtio_rng:
            require(synthetic_sd is not None, "virtual RNG requires the QEMU SD guest")
            args.extend(["-object", "rng-random,id=entropy,filename=/dev/urandom",
                         "-device", "virtio-rng-device,rng=entropy,bus=virtio-mmio-bus.0",
                         "-trace", "enable=virtio_rng_pushed,file=rng.trace"])
        if synthetic_sd is not None:
            # Both directories are temporary. No command-line image or host block device.
            require(not synthetic_sd.is_symlink() and synthetic_sd.is_file() and
                    synthetic_sd.stat().st_size in (256 << 20, 4 << 30), "expected synthetic SD image")
            (Path(tmp) / "sd.raw").hardlink_to(synthetic_sd)
            args.extend(["-drive", "if=none,id=sys,format=raw,snapshot=on,file=sd.raw",
                         "-device", "sdhci-pci,addr=01", "-device", "sd-card,drive=sys"])
        if external_ramdisk is not None:
            base, pattern = external_ramdisk
            for name, addr, blob in (("tree", expected_r2, tree), ("initrd", base, pattern)):
                (Path(tmp) / name).write_bytes(blob)
                args.extend(["-device", f"loader,file={name},force-raw=on,addr={addr:#x}"])
        env = os.environ.copy()
        env.pop("MID4X10_MINI_SRAM", None)
        env.pop("MID4X10_GIC_ALIAS", None)
        env.pop("MID4X10_EMPTY_SLOT", None)
        env.pop("MID4X10_CARD", None)
        env.pop("MID4X10_LVDS", None)
        env.pop("MID4X10_STOCK_TIMING", None)
        if stock_timing:
            require(diskless_board or (lvds and dw_card is not None),
                    "stock timing requires the diskless board or a DW card with LVDS")
            env["MID4X10_STOCK_TIMING"] = "1"
        if diskless_board:
            # The board emulator groups the CRU model with its panel registers.
            require(gic_alias and dw_card is None and synthetic_sd is None and not empty_slot and not lvds,
                    "diskless board requires GIC aliases and no storage")
            env["MID4X10_LVDS"] = "1"
        if lvds:
            require(dw_card is not None, "LVDS requires the DW card guest")
            env["MID4X10_LVDS"] = "1"
        if dw_card is not None:
            require(gic_alias and synthetic_sd is None and not empty_slot,
                    "DW card requires board IRQ aliases and a free slot")
            require(not dw_card.is_symlink() and dw_card.is_file(), "expected private DW board image")
            length = dw_card.stat().st_size
            if length != 4 << 30 or dw_data_mib != 1536:
                from fit_sd_image import check_sectors, inspect
                check_sectors(length // 512)
                inspect(dw_card, length // 512, data_mib=dw_data_mib)
            (Path(tmp) / "sd.raw").hardlink_to(dw_card)
            drive = "format=raw,snapshot=on,file=sd.raw"
            if after_snapshot is not None:
                # The overlay is private and disappears with the rest of tmp.
                subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-F", "raw",
                                "-b", "sd.raw", "guest.qcow2"], cwd=tmp, check=True)
                drive = "format=qcow2,file=guest.qcow2"
            args.extend(["-drive", "if=none,id=sys," + drive, "-device", "sd-card,bus=mid-sd,drive=sys"])
            env["MID4X10_CARD"] = "dma" if dw_dma else "1"
        if empty_slot:
            require(gic_alias and synthetic_sd is None, "empty slot requires board IRQ aliases")
            env["MID4X10_EMPTY_SLOT"] = "1"
        if alias_qemu:
            args[0] = str(alias_qemu.resolve(strict=True))
        if gic_alias:
            require(alias_qemu and loader_regs and not synthetic_sd, "alias requires board QEMU")
            env["MID4X10_GIC_ALIAS"] = "1"
        observation_error = None
        with subprocess.Popen(args, cwd=tmp, env=env, stdin=subprocess.DEVNULL) as vm:
            try:
                connect_debugger(sock, vm, address)
                before = struct.unpack_from("<16I", bytes.fromhex(request(sock, "g").decode()))
                require(before[15] == entry and before[2] == 0, "unexpected initial PC or r2")
                if external_ramdisk is not None:
                    # Preserve the complete register packet, including the target-specific tail.
                    regs = bytearray.fromhex(request(sock, "g").decode())
                    set_entry(regs, entry, expected_r2, loader_regs)
                    require(request(sock, "G" + regs.hex()) == b"OK", "cannot set Linux input registers")
                    require(request(sock, "g") == regs.hex().encode(), "unexpected input registers")
                require(request(sock, f"Z1,{IMAGE:x},4") == b"OK", "cannot arm breakpoint")
                require(request(sock, "c").startswith((b"T05", b"S05")), "no breakpoint stop")
                regs = struct.unpack_from("<16I", bytes.fromhex(request(sock, "g").decode()))
                require(regs[15] == IMAGE and regs[0] == 0 and regs[2] == expected_r2,
                        f"unexpected handoff pc={regs[15]:#x} r0={regs[0]:#x} r2={regs[2]:#x}")
                if loader_regs is not None:
                    require(regs[1] == loader_regs[1], "machine ID changed during decompression")
                    print(f"ARM bootrk handoff preserved r0=0 r1={regs[1]} r2={regs[2]:#x}")
                compare(sock, IMAGE, image)
                compare(sock, regs[2], tree)
                if external_ramdisk is not None:
                    compare(sock, base, pattern)
                    print(f"Matched {len(pattern)} external ramdisk bytes at {base:#x}")
                print(f"Stopped at pc={regs[15]:#x} r2={regs[2]:#x}, "
                      f"matched {len(image)} Image and {len(tree)} DTB bytes")
                # An explicit observer can continue into early Linux.
                if after_image is not None:
                    try:
                        after_image(sock)
                    except ValueError as exc:
                        if after_snapshot is None:
                            raise
                        observation_error = exc
                if virtio_rng:
                    check_rng_transfer((Path(tmp) / "rng.trace").read_bytes())
                    print("QEMU reported a positive virtio RNG transfer")
            finally:
                if after_snapshot is None:
                    vm.kill()
                else:
                    vm.terminate()
                    try:
                        vm.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        vm.kill()
                        raise
        if after_snapshot is not None:
            try:
                after_snapshot(Path(tmp))
            except Exception as exc:
                if observation_error is None:
                    raise
                raise observation_error from exc
            if observation_error is not None:
                raise observation_error


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    tree = read_local(args.build / "rk3126-midb147pce51-probe.dtb", BOOT)
    payload = check(args.build, read_local(args.archive, BOOT), tree)
    boot = args.build / "arch/arm/boot"
    syms = symbols(boot / "compressed/vmlinux")
    image = read_local(boot / "Image", 0x2000000)
    for entry in (0x60408000, 0x62000000):
        run(entry, payload, handoff(entry, payload, syms, len(image)), image, tree)
    print("Both decompressor paths verified. Firmware and physical boot remain untested.")
