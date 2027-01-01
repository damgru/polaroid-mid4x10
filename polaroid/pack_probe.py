#!/usr/bin/env python3
"""Reproduce the two local stock containers before packing a private RAM probe."""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile
import zlib

from check_stock import (BOOT, PAGE, RECOVERY, align, check_board, check_resource,
                         inspect, read_local, require)
from ram.build import build
from ram.smoke import smoke

ROOT = Path(__file__).resolve().parents[1]
RESOURCE = runpy.run_path(str(ROOT / "tools/make-resource.py"))


def pack(kernel, ramdisk, second, capacity):
    header = bytearray(PAGE)
    struct.pack_into("<8s8I", header, 0, b"ANDROID!", len(kernel), 0x60408000,
                     len(ramdisk), 0x62000000, len(second), 0x60f00000,
                     0x60088000, PAGE)
    # Rockchip legacy mkbootimg includes tags_addr through cmdline in the ID.
    # This field is for format interoperability, not authentication.
    image_id = hashlib.sha1(usedforsecurity=False)
    payload = bytearray()
    for part in (kernel, ramdisk, second):
        require(part and PAGE + len(payload) + align(len(part)) <= capacity,
                "empty component or image exceeds partition")
        image_id.update(part)
        image_id.update(struct.pack("<I", len(part)))
        payload.extend(part.ljust(align(len(part)), b"\0"))
    image_id.update(header[32:576])
    header[576:596] = image_id.digest()
    return bytes(header + payload)


def reproduce(data, capacity, dtb):
    kernel, second, size, _ = inspect(data, capacity, dtb)
    start = PAGE + align(len(kernel))
    rebuilt = pack(kernel, data[start:start + size], second, capacity)
    require(rebuilt.ljust(len(data), b"\0") == data, "stock round trip failed")
    return kernel, second


def _inflate(data, limit):
    stream = zlib.decompressobj(31)
    try:
        result = stream.decompress(data, limit + 1)
    except zlib.error as exc:
        raise ValueError("invalid probe gzip stream") from exc
    require(stream.eof and len(result) <= limit and not stream.unused_data,
            "incomplete, oversized or trailing probe gzip data")
    return result


def embedded_config(kernel):
    """Extract IKCONFIG from the ARM zImage independent of the build directory."""
    require(len(kernel) >= 60 and struct.unpack_from("<III", kernel, 36) ==
            (0x016f2818, 0, len(kernel)), "invalid probe zImage")
    # ARM head.S points to a size table. Its size word is the last four
    # bytes of the compressed Image, not the end of the entire zImage.
    table, = struct.unpack_from("<I", kernel, 56)
    require(60 <= table <= len(kernel) - 28, "invalid probe size table")
    count, magic, size_ptr = struct.unpack_from("<III", kernel, table)
    require(count == 6 and magic == 0x5a534c4b and table + 28 < size_ptr <= len(kernel) - 4,
            "unexpected ARM probe size table")
    start = kernel.find(b"\x1f\x8b\x08", table + 28, size_ptr)
    require(start >= 0, "missing gzip probe Image")
    image = _inflate(kernel[start:size_ptr + 4], 32 << 20)
    require(image.count(b"IKCFG_ST") == image.count(b"IKCFG_ED") == 1, "missing or ambiguous probe IKCONFIG")
    start = image.index(b"IKCFG_ST") + 8
    config = _inflate(image[start:image.index(b"IKCFG_ED")], 1 << 20).splitlines()
    require(b"CONFIG_IKCONFIG=y" in config and b"CONFIG_KERNEL_GZIP=y" in config,
            "unexpected probe IKCONFIG")
    return config


def check_probe_kernel(kernel, *, sd_wait=False, panel=False, snapshot=False):
    """Check the actual ARM payload before packaging, independent of the build directory."""
    config = embedded_config(kernel)
    if snapshot:
        require(sd_wait and not panel, "snapshot requires an isolated SD wait probe")
        for key in (b"CONFIG_MODULES", b"CONFIG_I2C", b"CONFIG_I2C_RK3X", b"CONFIG_SYSFS"):
            require([line for line in config if line.startswith(key + b"=")] == [key + b"=y"],
                    f"snapshot needs built-in {key.decode()}")
        require(not any(line.startswith((b"CONFIG_MFD_AXP20X", b"CONFIG_I2C_CHARDEV="))
                        and line.endswith((b"=m", b"=y")) for line in config),
                "unexpected PMIC driver or userspace I2C")
    if panel:
        require(sd_wait, "panel requires SD wait")
        for key in (b"CONFIG_ROCKCHIP_IOMMU", b"CONFIG_DRM_FBDEV_EMULATION", b"CONFIG_FB_DEVICE",
                    b"CONFIG_DRM_CLIENT_DEFAULT_FBDEV"):
            require(config.count(key + b"=y") == 1, f"missing panel option {key.decode()}")
        require(b"# CONFIG_MODULES is not set" in config, "expected a built-in panel kernel")
    if sd_wait:
        require(not any(line.startswith(b"CONFIG_USB_DUMMY_HCD=") for line in config),
                "keep the virtual USB host out of the probe")
        require([line for line in config if line.startswith(b"CONFIG_PANIC_TIMEOUT=")]
                == [b"CONFIG_PANIC_TIMEOUT=0"], "rebuild SD wait with CONFIG_PANIC_TIMEOUT=0")
        for key in (b"CONFIG_DEVTMPFS", b"CONFIG_USB_DWC2", b"CONFIG_USB_DWC2_PERIPHERAL",
                    b"CONFIG_USB_G_SERIAL", b"CONFIG_USB_U_SERIAL", b"CONFIG_ANDROID_BINDER_IPC",
                    b"CONFIG_ANDROID_BINDERFS", b"CONFIG_COMMON_CLK_ROCKCHIP", b"CONFIG_CLK_RK312X",
                    b"CONFIG_RESET_CONTROLLER"):
            require([line for line in config if line.startswith(key + b"=")] == [key + b"=y"],
                    f"SD wait needs built-in {key.decode()}")
    for key in (b"CONFIG_BLOCK", b"CONFIG_MMC", b"CONFIG_SMP"):
        require(config.count(b"# " + key + b" is not set") == 1
                and not any(line.startswith(key + b"=") for line in config),
                f"probe must disable {key.decode()}")


def wait_tree(tree, *, panel_build=None):
    """Keep UART2 off the two shared SD data pins in the probe kernel."""
    from check_sd_routing import check_console
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "wait.dtb"
        path.write_bytes(tree)
        for i in range(6):
            timer = f"/timer@{0x20044000 + i * 32:x}"
            status = subprocess.check_output(["fdtget", "-d", "okay", path, timer, "status"]).strip()
            require(status == (b"okay" if i < 2 else b"disabled"), "unexpected probe timer routing")
        uart = "/serial@20068000"
        usb = "/usb@10180000"
        require(subprocess.check_output(["fdtget", "-ts", path, usb, "status"]).strip() == b"okay",
                "USB peripheral disabled")
        subprocess.run(["fdtput", "-ts", path, uart, "status", "disabled"], check=True)
        subprocess.run(["fdtput", "-d", path, "/chosen", "stdout-path"], check=True)
        args = "console=ttyGS0 rdinit=/init mem=512M clk_ignore_unused pd_ignore_unused"
        subprocess.run(["fdtput", "-ts", path, "/chosen", "bootargs", args], check=True)
        # Firmware can replace the RAM banks with one contiguous bank.
        reserved = "/reserved-memory"
        trust = reserved + "/optee@68400000"
        subprocess.run(["fdtput", "-c", path, reserved, trust], check=True)
        for key in ("#address-cells", "#size-cells"):
            subprocess.run(["fdtput", "-tx", path, reserved, key, "1"], check=True)
        subprocess.run(["fdtput", path, reserved, "ranges"], check=True)
        subprocess.run(["fdtput", "-tx", path, trust, "reg", "68400000", "1000000"], check=True)
        subprocess.run(["fdtput", path, trust, "no-map"], check=True)
        if panel_build is not None:
            from sd_panel import enable_panel
            logo = reserved + "/boot-logo@9dc00000"
            subprocess.run(["fdtput", "-c", path, logo], check=True)
            subprocess.run(["fdtput", "-tx", path, logo, "reg", "9dc00000", "2000000"], check=True)
            subprocess.run(["fdtput", path, logo, "no-map"], check=True)
            enable_panel(path, panel_build)
        check_console(path)
        require(subprocess.check_output(["fdtget", "-ts", path, uart, "status"]).strip() == b"disabled",
                "UART2 overlaps microSD")
        return path.read_bytes()


def snapshot_payload(directory, profile):
    """Use a trusted private kernel build. Never accept a supplied initramfs."""
    require(profile in ("radio", "camera", "iomux", "irq"), "invalid snapshot profile")
    iomux = profile in ("iomux", "irq")
    path = "iomux/mid4x10_iomux.ko" if iomux else "axp192/mid4x10_snapshot.ko"
    module = read_local(directory / path, 1 << 20)
    fields = module.split(b"\0")
    require(module.startswith(b"\x7fELF\x01\x01\x01") and module[16:20] == b"\x01\x00\x28\x00",
            "unexpected ARM snapshot module")
    if iomux:
        require(b"name=mid4x10_iomux" in fields, "unexpected IOMUX module")
        return build(sd_wait=True, snapshot=module, iomux_snapshot=profile == "iomux", irq_snapshot=profile == "irq")
    require(b"name=mid4x10_snapshot" in fields and b"parmtype=camera:bool" in fields
            and b"alias=of:N*T*Cpolaroid,mid4x10-axp192-snapshot" in fields,
            "unexpected ARM snapshot module")
    return build(sd_wait=True, snapshot=module, camera_snapshot=profile == "camera")


def probe_tree(directory, *, panel=False, snapshot=None, sd_wait=True):
    require(not (panel and snapshot), "panel and snapshot are separate profiles")
    suffix = "snapshot" if snapshot and snapshot not in ("iomux", "irq") else "wait" if panel else "probe"
    path = directory / f"rk3126-midb147pce51-{suffix}.dtb"
    for node, key, expected in [
        ("/", "compatible", "polaroid,midb147pce51 rockchip,rk3126"),
        ("/usb@10180000", "dr_mode", "peripheral"),
        *((f"/mmc@{addr}", "status", "disabled")
          for addr in ("10214000", "10218000", "1021c000")),
    ]:
        result = subprocess.check_output(["fdtget", "-t", "s", path, node, key])
        require(result.strip() == expected.encode(), f"unexpected probe {node} {key}")
    tree = read_local(path, BOOT)
    if not sd_wait:
        require(not snapshot and not panel, "diagnostics require SD wait")
        return tree
    tree = wait_tree(tree, panel_build=directory if panel else None)
    if snapshot:
        from check_snapshot import check_snapshot
        with tempfile.TemporaryDirectory() as tmp:
            final = Path(tmp) / "snapshot.dtb"
            final.write_bytes(tree)
            check_snapshot(final, iomux=snapshot in ("iomux", "irq"))
    return tree


def check_wait_log(log, *, snapshot=False):
    lines = log.replace(b"\r", b"").splitlines()
    markers = (b"MIDB147PCE51: PID1 ready", b"MIDB147PCE51: binderfs protocol 8 x3 ready",
               b"MIDB147PCE51: diskless SD wait entered")
    if snapshot:
        # QEMU virt has no physical I2C0. Reject fabricated samples.
        loaded = b"MIDB147PCE51: snapshot module loaded"
        missing = (b"MIDB147PCE51: IOMUX unavailable" if snapshot in ("iomux", "irq")
                   else b"MIDB147PCE51: AXP192 unavailable")
        require([line for line in lines if line.startswith((b"MIDB147PCE51: AXP192", b"MIDB147PCE51: IOMUX"))] == [missing]
                and markers[1] in lines and markers[2] in lines
                and lines.count(loaded) == 1
                and lines.index(markers[1]) < lines.index(loaded) < lines.index(missing) < lines.index(markers[2]),
                "missing or unexpected snapshot result")
    require([line for line in lines if line in markers] == list(markers), "missing SD wait sequence")
    for marker in (b"Kernel panic", b"Restarting system", b"requesting reboot", b"probe failed"):
        require(marker not in log, "SD wait probe failed or restarted")


def smoke_wait(kernel, payload, *, panel=False, snapshot=None, directory=None):
    expected = snapshot_payload(directory, snapshot) if snapshot else build(sd_wait=True, panel=panel)
    require(payload == expected, "unexpected SD wait archive")
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "wait.gz"
        archive.write_bytes(payload)
        # Observe beyond the original 20-second automatic reboot window.
        try:
            subprocess.run(["qemu-system-arm", "-M", "virt", "-cpu", "cortex-a7", "-m", "512",
                            "-nodefaults", "-nographic", "-serial", "stdio", "-no-reboot", "-nic", "none",
                            "-kernel", kernel, "-initrd", archive, "-append", "console=ttyAMA0 rdinit=/init"],
                           timeout=30, stdin=subprocess.DEVNULL, capture_output=True)
        except subprocess.TimeoutExpired as exc:
            check_wait_log(exc.stdout or b"", snapshot=snapshot)
            print("Diskless PID1 and Binder ready, QEMU still running at 30 seconds")
            return
        raise ValueError("SD wait VM exited early")


def make_probe(args):
    dtb = read_local(args.dtb, BOOT)
    check_board(dtb)
    boot = reproduce(read_local(args.boot, BOOT), BOOT, dtb)
    recovery = reproduce(read_local(args.recovery, RECOVERY), RECOVERY, dtb)
    require(boot == recovery, "stock kernel or RSCE mismatch")
    print("Both stock containers reproduced byte for byte")
    kernel = read_local(args.build / "arch/arm/boot/zImage", BOOT)
    sd_wait = getattr(args, "sd_wait", False)
    panel = getattr(args, "panel", False)
    snapshot = getattr(args, "snapshot", None)
    check_probe_kernel(kernel, sd_wait=sd_wait, panel=panel, snapshot=bool(snapshot))
    tree = probe_tree(args.build, panel=panel, snapshot=snapshot, sd_wait=sd_wait)
    entries = RESOURCE["read_entries"](boot[1])
    second = RESOURCE["write_image"](boot[1], [("rk-kernel.dtb", tree), entries[1]])
    check_resource(second, tree)
    payload = snapshot_payload(args.build, snapshot) if snapshot else build(sd_wait=sd_wait, panel=panel)
    image = pack(kernel, payload, second, BOOT)
    embedded, _ = reproduce(image, BOOT, tree)
    start = PAGE + align(len(embedded))
    size, = struct.unpack_from("<I", image, 16)
    with tempfile.TemporaryDirectory() as tmp:
        zimage = Path(tmp) / "zImage"
        zimage.write_bytes(embedded)
        if sd_wait:
            smoke_wait(zimage, image[start:start + size], panel=panel, snapshot=snapshot, directory=args.build)
        else:
            smoke(zimage, True, image[start:start + size], memory=512)
    return image


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dtb", "boot", "recovery", "build", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--sd-wait", action="store_true", help="repeat USB status without automatic reboot")
    parser.add_argument("--snapshot", choices=("radio", "camera", "iomux", "irq"), help="isolated GRF or AXP192 reading with --sd-wait")
    parser.add_argument("--panel", action="store_true", help="enable the diskless LVDS status pattern with --sd-wait")
    args = parser.parse_args()
    try:
        require(ROOT not in args.output.resolve().parents, "output must be outside checkout")
        image = make_probe(args)
        with os.fdopen(os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
            out.write(image)
        print(f"Private probe: {len(image)} bytes. No device operations performed.")
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
