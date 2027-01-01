#!/usr/bin/env python3
"""Round trip the Polaroid legacy boot slot and start Android from a temporary SD image."""
import argparse
import re
from pathlib import Path
import struct
import subprocess
import tempfile
from uuid import UUID

from check_radio import cells, check_sdio_voltage, sdio_bus_pins
from check_sd_routing import check_console, check_routing
from check_stock import BOOT, PAGE, RECOVERY, align, check_board, read_local, require
from pack_probe import RESOURCE, pack, reproduce
from recover_boot_regions import FW_BASE, STARTS, check_layout, checked_payload
from ram import sd_card, system_disk
from ram.smoke import run_guest


def stock_layout(record):
    require(len(record) == 4096, "expected one complete parameter record")
    extents = check_layout(checked_payload(record, b"PARM"))
    layout = sd_card.Layout(*extents[b"boot"], *extents[b"system"], extents[b"userdata"][0])
    require(layout.boot_size == BOOT, "wrong boot slot size")
    return layout


def parameter_slots():
    return range(FW_BASE * sd_card.SECTOR, STARTS[0] * sd_card.SECTOR, 1024 * sd_card.SECTOR)


def verify_parameters(disk, record):
    disk.seek(64 * sd_card.SECTOR)
    length = (FW_BASE - 64) * sd_card.SECTOR
    require(disk.read(length) == bytes(length), "unexpected loader in reserved area")
    for offset in parameter_slots():
        disk.seek(offset)
        copy = disk.read(4096)
        require(copy == record, "parameter readback mismatch")
    return stock_layout(copy)


def reserve_logo(path, *, virtual=False):
    # QEMU virt starts 512 MiB below the RK3126 and uses two-cell addresses.
    base = 0x40000000 if virtual else 0x60000000
    prefix = (0,) if virtual else ()
    width = str(len(prefix) + 1)
    memory = f"/memory@{base:x}"
    logo = base + 0x3dc00000
    region = f"/reserved-memory/boot-logo@{logo:x}"
    require(cells(path, memory, "reg") == prefix + (base,) + prefix + (0x40000000,),
            "expected one GiB of RAM")
    for key in ("#address-cells", "#size-cells"):
        require(cells(path, "/", key) == (int(width),), "unexpected DT cell width")
    subprocess.run(["fdtput", "-c", path, "/reserved-memory", region], check=True)
    for key in ("#address-cells", "#size-cells"):
        subprocess.run(["fdtput", "-t", "u", path, "/reserved-memory", key, width], check=True)
    subprocess.run(["fdtput", path, "/reserved-memory", "ranges"], check=True)
    reg = prefix + (logo,) + prefix + (0x02000000,)
    subprocess.run(["fdtput", "-t", "u", path, region, "reg", *map(str, reg)], check=True)
    subprocess.run(["fdtput", path, region, "no-map"], check=True)
    require(cells(path, region, "reg") == reg, "logo reservation lost")


def expand_board(path, stock):
    for index in range(4):
        cpu = 0xf00 + index
        require(cells(stock, f"/cpus/cpu@{index}", "reg") ==
                cells(path, f"/cpus/cpu@{cpu:x}", "reg") == (cpu,), "unexpected CPU ID")
    require(cells(path, "/sram@10080000", "ranges") == (0, 0x10080000, 0x2000) and
            cells(path, "/sram@10080000/smp-sram@0", "reg") == (0, 16), "unexpected SMP SRAM")
    require(cells(path, "/memory@60000000", "reg") == (0x60000000, 0x20000000),
            "unexpected probe RAM")
    subprocess.run(["fdtput", "-t", "x", path, "/memory@60000000", "reg",
                    "60000000", "40000000"], check=True)
    reserve_logo(path)


def virtual_tree(path):
    subprocess.run(["qemu-system-arm", "-M", f"virt,highmem=off,dumpdtb={path}", "-cpu", "cortex-a7",
                    "-smp", "4", "-m", "1024", "-nodefaults", "-nographic"], check=True)
    reserve_logo(path, virtual=True)
    return path


def isolate_boot_cpu(path):
    # ARM warns if DT lists more CPU nodes than nr_cpus. Only the PMU
    # interrupt-affinity list in this board tree references the other cores.
    require(subprocess.check_output(["fdtget", path, "/cpus", "enable-method"]).strip()
            == b"rockchip,rk3036-smp", "unexpected SMP method")
    for i in range(4):
        require(cells(path, f"/cpus/cpu@f0{i}", "reg") == (0xf00 + i,), "unexpected CPU ID")
    subprocess.run(["fdtput", "-r", path, "/arm-pmu", "/cpus/cpu@f01",
                    "/cpus/cpu@f02", "/cpus/cpu@f03"], check=True)
    subprocess.run(["fdtput", "-d", path, "/cpus", "enable-method"], check=True)
    require(subprocess.check_output(["fdtget", "-l", path, "/cpus"]).split() == [b"cpu@f00"],
            "unexpected secondary CPU node")


def board_tree(source, path, boot_uuid, *, full_stock=None, firmware_banks=False, boot_cpu_only=False,
               vm_kmsg=False):
    path.write_bytes(read_local(source, BOOT))

    def prop(node, key):
        return subprocess.check_output(["fdtget", path, node, key], text=True).strip()

    require(prop("/", "compatible") == "polaroid,midb147pce51 rockchip,rk3126",
            "wrong board")
    children = subprocess.check_output(["fdtget", "-l", path, "/"], text=True).split()
    require("mmc@1021c000" not in children and
            prop("/mmc@10214000", "status") == "okay" and
            prop("/mmc@10218000", "status") == "disabled" and
            prop("/serial@20064000", "status") == "disabled" and
            prop("/serial@20068000", "status") == "disabled", "unsafe SD routing")
    check_routing(path)
    check_sdio_voltage(path)
    check_console(path)
    if "radio-gpio" in children or "wlan-pwrseq" in children:
        sdio_bus_pins(path, migrate=True)
        for node in ("/radio-gpio", "/wlan-pwrseq", "/i2c@20072000", "/i2c@20072000/pmic@34",
                     "/serial@20064000/bluetooth"):
            require(prop(node, "status") == "disabled", "unverified radio path enabled")
    if "video-capture@1010a000" in children:
        for node in ("/video-capture@1010a000", "/i2c@20072000/camera@31", "/i2c@20072000/camera@3c"):
            require(prop(node, "status") == "disabled", "unverified camera path enabled")
    if "power-monitor" in children:
        for node in ("/power-monitor", "/i2c@20072000/rtc@51"):
            require(prop(node, "status") == "disabled", "unverified power path enabled")
    if "codec@20030000" in children or "sound" in children:
        for node in ("/sound", "/codec@20030000", "/i2s@10200000", "/i2s@10220000"):
            require(prop(node, "status") == "disabled", "unverified audio path enabled")
    if "iommu@1010e300" in children:
        for node in ("/vop@1010e000", "/iommu@1010e300", "/video-codec@10106000", "/iommu@10106800"):
            require(prop(node, "status") == "disabled", "unverified display or codec DMA enabled")
        require(prop("/vop@1010e000", "iommus") == prop("/iommu@1010e300", "phandle"),
                "unexpected VOP translation unit")
    args = prop("/chosen", "bootargs").split()
    require(len(args) == 6 and set(args) == {"console=ttyGS0", "rdinit=/init", "mem=512M", "maxcpus=1",
                          "clk_ignore_unused", "pd_ignore_unused"}, "unexpected SD arguments")
    if full_stock:
        require(prop("/cpus", "enable-method") == "rockchip,rk3036-smp", "unexpected SMP method")
        expand_board(path, full_stock)
        args[args.index("mem=512M")] = "mem=1024M"
        args[args.index("maxcpus=1")] = "maxcpus=4"
    if boot_cpu_only:
        # maxcpus=1 still calls rockchip_smp_prepare_cpus on a four-core SoC.
        args[args.index("maxcpus=4" if full_stock else "maxcpus=1")] = "maxcpus=0"
        args.append("nr_cpus=1")
        isolate_boot_cpu(path)
    if firmware_banks:
        # ARM mem= recreates a single contiguous bank even if U-Boot supplied two.
        require(full_stock, "firmware banks require the full stock profile")
        args.remove("mem=1024M")
    if "radio-gpio" in children:
        args.append("firmware_class.path=/vendor/firmware")
    cmdline = " ".join(args + ["androidboot.hardware=mid4x10",
                               "androidboot.boot_part_uuid=" + boot_uuid])
    if vm_kmsg:
        cmdline += " printk.devkmsg=on"
    subprocess.run(["fdtput", "-t", "s", path, "/chosen", "bootargs", cmdline], check=True)
    require(prop("/chosen", "bootargs") == cmdline, "DT boot arguments lost")
    return path.read_bytes(), cmdline


def sd_bootconfig(payload, boot_uuid):
    """Keep the Linux XBC footer at the legacy page boundary, even for rounded reads."""
    require(str(UUID(boot_uuid)) == boot_uuid, "expected canonical boot partition UUID")
    data = (f'androidboot.hardware = "mid4x10"\n'
            f'androidboot.boot_part_uuid = "{boot_uuid}"\n').encode() + b"\0"
    data += bytes(-len(data) % 4)
    trailer = data + struct.pack("<II", len(data), sum(data)) + b"#BOOTCONFIG\n"
    return payload + bytes(-(len(payload) + len(trailer)) % PAGE) + trailer


def mismatched_card(payload):
    """Use a different card ID in a valid XBC while the command line names the right card."""
    length, checksum, magic = struct.unpack("<II12s", payload[-20:])
    require(magic == b"#BOOTCONFIG\n" and 0 < length < PAGE, "unexpected XBC trailer")
    data = payload[-20-length:-20]
    require(sum(data) == checksum, "XBC checksum mismatch")
    match = re.search(rb'androidboot.boot_part_uuid = "([0-9a-f-]{36})"', data)
    require(match is not None, "missing boot partition UUID")
    correct = UUID(match[1].decode())
    other = UUID(int=correct.int ^ 1)
    return sd_bootconfig(payload[:-20-length], str(other)), str(correct)


def virtual_pmic(path):
    bus = "/mid4x10-test-bus"
    pmic = bus + "/pmic@34"
    monitor = "/power-monitor"
    subprocess.run(["fdtput", "-cp", path, pmic], check=True)
    for node, key, kind, value in ((bus, "#address-cells", "u", "1"), (bus, "#size-cells", "u", "0"),
                                   (pmic, "compatible", "s", "x-powers,axp192"), (pmic, "reg", "x", "34"),
                                   (pmic, "phandle", "x", "10000"), (monitor, "pmic", "x", "10000"),
                                   (monitor, "status", "s", "okay")):
        subprocess.run(["fdtput", "-t", kind, path, node, key, value], check=True)


def pack_card(args, tmp, system, modules, *, selector_record=False):
    use_config = getattr(args, "bootconfig", False)
    guarded = getattr(args, "sd_guard", False)
    require(not guarded or use_config, "SD guard requires bootconfig")
    if use_config:
        settings = (args.build / ".config").read_text().splitlines()
        require("CONFIG_BOOT_CONFIG=y" in settings and "CONFIG_BOOT_CONFIG_FORCE=y" in settings,
                "rebuild the SD kernel with forced bootconfig support")
    selector = getattr(args, "selector", None)
    require(not selector_record or (selector and guarded and getattr(args, "boot_cpu_only", False)),
            "stored selector requires guarded CPU0 board profile and private U-Boot")
    require(not selector or args.stock_layout, "--selector needs --stock-layout")
    stock = read_local(args.stock_dtb, BOOT)
    check_board(stock)
    original = reproduce(read_local(args.boot, BOOT), BOOT, stock)
    require(original == reproduce(read_local(args.recovery, RECOVERY), RECOVERY, stock),
            "stock kernel or resources differ")
    record = read_local(args.stock_layout, 4096) if args.stock_layout else None
    layout = stock_layout(record) if record else None
    data_size = args.data_mib * sd_card.MIB
    metadata = getattr(args, "metadata", False)
    card, uuid = sd_card.make_card(tmp, system, layout=layout, data_size=data_size, metadata=metadata,
                                   compact=getattr(args, "compact", False))
    offset = layout.boot if layout else sd_card.BOOT_START
    tree, cmdline = board_tree(args.build / "rk3126-midb147pce51-sd.dtb", tmp / "sd.dtb", uuid,
                              full_stock=args.stock_dtb if args.full_ram else None,
                              firmware_banks=getattr(args, "firmware_banks", False),
                              boot_cpu_only=getattr(args, "boot_cpu_only", False),
                              vm_kmsg=getattr(args, "vm_kmsg", False))
    lvds = getattr(args, "lvds", False)
    vm_render = getattr(args, "vm_render", False)
    require(not vm_render or (lvds and getattr(args, "vm_kmsg", False)),
            "render node requires disposable LVDS VM")
    require(not lvds or (getattr(args, "single_bank", False) and args.boot_cpu_only),
            "LVDS requires a single bank and isolated CPU")
    if getattr(args, "single_bank", False):
        require(args.full_ram and args.firmware_banks and guarded, "single bank needs guarded full RAM")
        path = tmp / "sd.dtb"
        node = "/reserved-memory/optee@68400000"
        subprocess.run(["fdtput", "-c", path, node], check=True)
        subprocess.run(["fdtput", "-t", "x", path, node, "reg", "68400000", "1000000"], check=True)
        subprocess.run(["fdtput", path, node, "no-map"], check=True)
        if lvds:
            from sd_panel import enable_panel
            enable_panel(path, args.build)
            if vm_render or getattr(args, "vm_touch", False):
                board = ["polaroid,midb147pce51", "rockchip,rk3126"]
                actual = subprocess.check_output(["fdtget", "-ts", path, "/", "compatible"], text=True)
                require(actual.split() == board, "unexpected LVDS VM board")
                subprocess.run(["fdtput", "-ts", path, "/", "compatible", *board, "linux,dummy-virt"],
                               check=True)
        if getattr(args, "vm_pmic", False):
            require(lvds and args.vm_touch, "PMIC bus requires disposable LVDS guest")
            virtual_pmic(path)
        tree = path.read_bytes()
    entries = RESOURCE["read_entries"](original[1])
    resource = RESOURCE["write_image"](original[1], [("rk-kernel.dtb", tree), entries[1]])
    kernel = read_local(args.build / "arch/arm/boot/zImage", BOOT)
    require(len(kernel) >= 48 and struct.unpack_from("<III", kernel, 36) ==
            (0x016f2818, 0, len(kernel)), "invalid zImage")
    if guarded:
        from sd_guard import guard_layout
    payload = system_disk.first_stage((args.product / "ramdisk/init").read_bytes(), sd=True,
                                      extra=modules, metadata=metadata, sd_guard_uuid=uuid if guarded else None,
                                      sd_sectors=getattr(args, "sd_sectors", None),
                                      **(guard_layout(card) if guarded else {}))
    if use_config:
        payload = sd_bootconfig(payload, uuid)
        # Model firmware dropping both Android properties, keeping VM hardware options.
        cmdline = " ".join(arg for arg in cmdline.split() if not arg.startswith("androidboot."))
    image = pack(kernel, payload, resource, BOOT)
    with card.open("r+b") as disk:
        if layout:
            for position in parameter_slots():
                disk.seek(position)
                disk.write(record)
        disk.seek(offset)
        disk.write(image)
        if layout:
            mapped = verify_parameters(disk, record)
            require(mapped == layout, "GPT and legacy offsets disagree")
            offset = mapped.boot
            print("Verified eight PARM copies, blank loader area and stock-aligned GPT")
            if selector_record:
                # The output is a newly created regular file in a private directory.
                from check_sd_selector import headers
                marker = headers()[2]
                disk.seek(64 * sd_card.SECTOR)
                disk.write(marker)
                disk.seek(64 * sd_card.SECTOR)
                length = (FW_BASE - 64) * sd_card.SECTOR
                require(disk.read(length) == marker.ljust(length, b"\0"), "unexpected SD prefix")
        disk.seek(offset)
        slot = disk.read(BOOT)
    if selector:
        from check_sd_selector import check_card
        with card.open("rb") as disk, system.open("rb") as filesystem:
            check_card(selector, disk, record, slot, filesystem.read(4096), selector_record=selector_record)
    embedded, _ = reproduce(slot, BOOT, tree)
    start = PAGE + align(len(embedded))
    size, = struct.unpack_from("<I", slot, 16)
    require(slot[:len(image)] == image, "boot slot changed on readback")
    print(f"Verified legacy boot slot: {len(image)} bytes of {BOOT}")
    # QEMU supplies its own hardware DT, UART and boot protocol.
    zimage = tmp / "zImage"
    zimage.write_bytes(embedded)
    cmdline = cmdline.replace("console=ttyGS0 ", "") + " printk.devkmsg=on loglevel=8 panic=1"

    return card, zimage, slot[start:start + size], cmdline


def boot(args, tmp):
    require(not args.accounting or args.art, "--accounting needs --art")
    require(not args.sqlite or args.art, "--sqlite needs --art")
    require(not args.apex_mounts or args.art, "--apex-mounts needs --art")
    require(not args.quota or args.fuse, "--quota needs --fuse")
    require(not args.sensor_stream or args.sensor_hal, "--sensor-stream needs --sensor-hal")
    gralloc, vkms = args.camera_capture or (None, None)
    cif = args.camera_cif or bool(gralloc)
    require(not cif or args.camera_hal, "Virtual CIF needs --camera-hal")
    require(not args.camera_hal or args.servicemanager, "--camera-hal needs --servicemanager")
    require(not args.vendor_reload or args.radio_firmware, "--vendor-reload needs --radio-firmware")
    modules = system_disk.input_modules(args.build, stream=args.sensor_stream, touch=args.touch,
                                        camera_cif=cif, camera_capture=vkms,
                                        radio=args.radio_firmware, check_radio=bool(args.radio_firmware))
    system = system_disk.make_disk(tmp, args.product, args.policy, args.aosp, sd=True, zram=True,
                                   usb=args.usb, sqlite=args.sqlite, art=args.art, apex_mounts=args.apex_mounts,
                                   fuse=args.fuse, quota=args.quota, accounting=args.accounting,
                                   services=args.servicemanager, sensors=args.sensor_hal, camera=args.camera_hal,
                                   camera_cif=cif, camera_capture=gralloc,
                                   stream=args.sensor_stream, touch=bool(args.touch),
                                   reload_modules=modules if args.vendor_reload else None)
    data_size = args.data_mib * sd_card.MIB
    card, zimage, payload, cmdline = pack_card(args, tmp, system, modules)

    def inspect(original, guest):
        sd_card.verify_writes(original, guest, data_size=data_size, readback=second,
                              fuse=args.fuse, art=bool(args.art), sqlite=bool(args.sqlite))
        if args.reboot and not second:
            # Both paths belong to this temporary run. Preserve the verified first boot.
            guest.replace(original)

    guest_dtb = virtual_tree(tmp / "virt.dtb") if args.full_ram else None
    if args.bootconfig:
        bad, correct = mismatched_card(payload)
        wrong = run_guest(zimage, bad, 1024 if args.full_ram else 512,
                          cmdline + " androidboot.boot_part_uuid=" + correct,
                          system_disk=card, cpus=4, sd=True, dtb=guest_dtb)
        require(b"Load bootconfig:" in wrong and b"mmcblk0: p1 p2 p3" in wrong and
                b"boot partition not found after polling timeout" in wrong and
                b"Switching root" not in wrong and b"target=/system" not in wrong,
                "wrong XBC UUID must block mounting even with the correct command line UUID")
        print("Android rejected mismatched bootconfig before mounting system")
    for second in ([False, True] if args.reboot else [False]):
        extra_args = " androidboot.mid4x10_readback=sd-next" if second else ""
        log = run_guest(zimage, payload, 1024 if args.full_ram else 512, cmdline + extra_args,
                        system_disk=card, cpus=4, sd=True, inspect_card=inspect, dtb=guest_dtb)
        if args.bootconfig:
            require(b"Load bootconfig:" in log, "kernel did not load SD bootconfig")
            print("Verified bootconfig with no hardware or UUID on the kernel command line")
        verify_boot(args, log)
        print(f"Verified persistent marker and isolated writes on {args.data_mib} MiB external data")
        if second:
            print("Second Android init read back the first boot marker")


def verify_full_ram(log):
    require(b"OF: reserved mem: 0x7dc00000..0x7fbfffff (32768 KiB) nomap non-reusable boot-logo@7dc00000"
            in log, "missing QEMU logo reservation")
    require(re.search(rb"Memory: [0-9]+K/1048576K available .* [1-9][0-9]*K highmem\)", log),
            "missing ARM HighMem or wrong RAM size")


def verify_boot(args, log):
    system_disk.verify(log, sd=True, online=4 if args.full_ram else 1)
    if args.full_ram:
        verify_full_ram(log)
    if args.art:
        from ram.art_smoke import verify_sd
        verify_sd(log, mounted=args.apex_mounts)
        if args.apex_mounts:
            print("Java checked three read-only APEX mounts, linker, Bionic, ICU and Warsaw time offsets")
        print("Android init ran ARM32 ART as shell and verified Java data on SD")
    if args.accounting:
        system_disk.verify_shell_probe(log, "mid4x10-accounting")
        print("ARM libunwindstack self-read, ext4 write accounting and schedstat passed")
    if args.sqlite:
        system_disk.verify_sqlite(log)
        print("SQLite WAL reader isolation, writer exclusion and flock passed")
    if args.fuse:
        system_disk.verify_fuse(log, args.quota)
        if args.quota:
            print("User, group and project usage verified in the installd domain")
        print("Android libfuse shared storage verified between vold and shell domains")
    if args.usb:
        system_disk.verify_usb(log)
        print("Android init mounted all three USB FunctionFS control endpoints")
    if args.radio_firmware:
        system_disk.verify_radio(log)
        print("RTL8723BS modules, signed regulatory database and three first-stage firmware requests verified")
    if args.vendor_reload:
        system_disk.verify_reload(log, args.touch)
        print("Kernel firmware readback from system/vendor passed under enforcing SELinux")
    if args.touch:
        system_disk.verify_touch(log)
        print("Silead firmware, Android input permissions and two-finger tracking verified in QEMU")
    if args.servicemanager:
        system_disk.verify_manager(log)
        print("Android servicemanager registered and answered remote NDK Binder pings")
    if args.camera_hal:
        system_disk.verify_camera_hal(log, cif=args.camera_cif or bool(args.camera_capture),
                                      capture=bool(args.camera_capture))
        print("Remote Camera Provider AIDL V4 discovery passed through the platform registry")
        if args.camera_capture:
            print("Verified two virtual VGA frames, shared DMA-BUF reuse and FMQ timestamps")
        elif args.camera_cif:
            print("Configured virtual front camera for VGA preview and closed the session")
    if args.sensor_hal:
        system_disk.verify_sensor_hal(log, args.sensor_stream)
        if args.sensor_stream:
            print("Received ten STK8312 samples and flush completion over the Android FMQ")
        print("Remote Sensors AIDL V3 returned the STK8312 through the platform registry")
    system_disk.verify_zram(log)
    print("Android SD mount, root switch, coldboot and zram passed",
          "on four virtual CPUs at 1024 MiB" if args.full_ram else "on one virtual CPU at 512 MiB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full-ram", action="store_true", help="use 1 GiB and four cores with logo reserved")
    parser.add_argument("--reboot", action="store_true", help="restart QEMU with the first guest's data")
    parser.add_argument("--data-mib", type=int, default=sd_card.DATA_SIZE // sd_card.MIB,
                        help="temporary external data partition in MiB (32 to 4096)")
    parser.add_argument("--vendor-reload", action="store_true", help="repeat firmware reads after switch_root")
    parser.add_argument("--radio-firmware", type=Path, help="directory with private rtlwifi and rtl_bt inputs")
    parser.add_argument("--touch", type=Path, help="QEMU only: private Silead firmware for simulated gestures")
    parser.add_argument("--sensor-stream", action="store_true", help="load QEMU input module and check FMQ")
    parser.add_argument("--camera-cif", action="store_true", help="open a virtual GC0329 and configure VGA")
    parser.add_argument("--camera-capture", type=Path, nargs=2, metavar=("GRALLOC", "VKMS"),
                        help="also check two CIF frames via VKMS")
    parser.add_argument("--camera-hal", type=Path, metavar="DIR", help="standalone camera provider and discovery client")
    parser.add_argument("--sensor-hal", type=Path, help="directory produced by build_sensor_probe.py")
    parser.add_argument("--servicemanager", type=Path, help="product tree with platform servicemanager")
    parser.add_argument("--accounting", action="store_true", help="check unwinding and process stats with --art")
    parser.add_argument("--sqlite", type=Path, help="Soong .intermediates directory with ARM SQLite and ICU")
    parser.add_argument("--apex-mounts", action="store_true", help="mount ARM runtime, i18n and tzdata for ART")
    parser.add_argument("--art", nargs=2, type=Path, metavar=("ROOT", "D8_JAR"))
    parser.add_argument("--quota", action="store_true", help="check ext4 accounting with --fuse")
    parser.add_argument("--fuse", action="store_true", help="test emulated storage via AOSP libfuse")
    parser.add_argument("--usb", action="store_true", help="exercise the board USB init actions")
    parser.add_argument("--bootconfig", action="store_true", help="discover the SD card via the initrd bootconfig")
    parser.add_argument("--selector", type=Path, help="emulate the recovered stock SD selector with --stock-layout")
    parser.add_argument("--stock-layout", type=Path, help="local 4096-byte PARM record for SDHC test")
    for name in ("build", "product", "aosp", "policy", "stock_dtb", "boot", "recovery"):
        parser.add_argument(name, type=Path)
    with tempfile.TemporaryDirectory() as tmp:
        boot(parser.parse_args(), Path(tmp))
