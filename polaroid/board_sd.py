#!/usr/bin/env python3
"""Build a private RK3126 Android SD diagnostic. Never open a device for writing."""
import argparse
from contextlib import nullcontext
import hashlib
import os
import re
from pathlib import Path
import subprocess
import tempfile
from uuid import UUID

from check_appended import symbols
from check_boot_memory import check_build
from check_fdt_relocation import relocate
from check_radio import cells, check_radio_power
from check_sd_parm import selection
from check_sd_routing import check_console, check_routing
from check_sd_selector import load
from check_stock import BOOT, read_local, require
from loader_cmdline import android_record
from qemu_early import (RATE, TRUST_BASE, TRUST_SIZE, android_entry, check_sd_medium,
                        check_timer, gic_tree, observe, verify_slot)
from qemu_handoff import run as decompress
from qemu_stock_reset import run
from ram.sd_card import MIB, PRODUCT_FSTAB
from ram.system_disk import first_stage, input_modules
from check_mini_storage import populate_uboot, replay_stored, store_uboot
from sd_boot import pack_card, parameter_slots
from sd_guard import geometry, guard_layout, partition_table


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


def check_panic_policy(kernel, *, alias_vm=False):
    from pack_probe import embedded_config
    config = embedded_config(kernel)
    values = [line for line in config if line.startswith(b"CONFIG_PANIC_TIMEOUT=")]
    if alias_vm and values == [b"CONFIG_PANIC_TIMEOUT=10"]:
        print("Legacy QEMU-only kernel with automatic restart after panic")
        return False
    require(values == [b"CONFIG_PANIC_TIMEOUT=0"], "rebuild Android SD with CONFIG_PANIC_TIMEOUT=0")
    return True


def check_args(line, uid):
    check_sd_medium(line)
    require(str(UUID(uid)) == uid and UUID(uid).int, "invalid SD boot UUID")
    # Linux next_arg also accepts a quoted whole argument, e.g. "panic=10".
    require('"' not in line, "unexpected quoted boot argument")
    words = line.split()
    for arg in ("console=ttyGS0", "rdinit=/init", "maxcpus=0", "nr_cpus=1",
                "androidboot.hardware=mid4x10", "androidboot.boot_part_uuid=" + uid):
        require([w for w in words if w.partition("=")[0] == arg.partition("=")[0]] == [arg],
                "missing or conflicting board boot argument")
    require(not any(w.partition("=")[0] in ("mem", "initrd", "init", "panic", "androidboot.selinux",
                "androidboot.boot_device", "androidboot.bootdevice", "androidboot.boot_devices",
                "androidboot.storagemedia") for w in words), "unexpected boot override")


def check_tree(path, uid, *, single_bank=False):
    check_routing(path, require_cd_gpio=True)
    check_console(path)
    require(subprocess.check_output(["fdtget", "-l", path, "/cpus"]).split() == [b"cpu@f00"] and
            cells(path, "/cpus/cpu@f00", "reg") == (0xf00,), "expected isolated board CPU0")
    line = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"], text=True)
    check_args(line, uid)
    banks = (0x60000000, 0x08400000, 0x69400000, 0x36c00000)
    if single_bank:
        banks = (0x60000000, 1 << 30)
        node = "/reserved-memory/optee@68400000"
        require(cells(path, node, "reg") == (TRUST_BASE, TRUST_SIZE)
                and cells(path, node, "no-map") == (), "missing trust no-map")
    require(cells(path, "/memory@60000000", "reg") == banks, "unexpected DRAM banks")
    return line.rstrip("\n")


def vm_entries(data, directory):
    result = subprocess.run(["debugfs", "-R", "ls -p " + directory, data],
                            capture_output=True, check=True)
    require(not result.stderr.splitlines()[1:], "cannot read guest diagnostic directory")
    names = []
    for line in result.stdout.splitlines():
        if not line:
            continue
        fields = line.split(b"/")
        require(len(fields) == 8 and fields[1].isdigit(), "invalid guest directory listing")
        if int(fields[1]):
            names.append(fields[5])
    require(names[:2] == [b".", b".."], "missing guest directory")
    return names[2:]


def vm_art_cache(data):
    """Count only generated artifacts belonging to the fixed APEX APK profile."""
    from android import build_apex_preopt as pre
    names = set(vm_entries(data, "/dalvik-cache/arm"))
    expected = {pre.stem(apk).encode() + ext for apk in pre.targets() for ext in (b".dex", b".vdex")}
    return len(expected & names)


def check_vm_crashes(data):
    """Report only categories. Never print files or guest names."""
    require(not vm_entries(data, "/tombstones"), "guest native crash files present")
    require(not vm_entries(data, "/anr"), "guest ANR files present")
    for record in vm_entries(data, "/system/dropbox"):
        tag = record.partition(b"@")[0].lower()
        require(not re.search(rb"(?:^|_)(?:crash|anr|watchdog|tombstone)(?:_|$)", tag),
                "guest DropBox crash, ANR or watchdog record")


def vm_logcat(data):
    from audit_image import Ext4
    names = vm_entries(data, "/misc/logd")
    logs = sorted(name for name in names if name not in (b"logcat.id", b"event-log-tags"))
    require(1 <= len(logs) <= 8 and logs == [b"logcat"] + [b"logcat.%03d" % i for i in range(1, len(logs))],
            "missing or unexpected VM logcat rotation")
    fs = Ext4(data)
    return b"".join(fs.contents("/misc/logd/" + name.decode(), limit=8 << 20) for name in reversed(logs))


def check_vm_user_boot(samples, log, *, wake=False):
    from check_launch import check_launch, server_fork
    from qemu_early import VM_SAMPLES, VM_WAKE_SAMPLES, check_vm_system_server
    stride, remainder = divmod(len(samples), VM_WAKE_SAMPLES if wake else VM_SAMPLES["vm-boot-property"])
    require(not remainder and stride > 1 and (stride - 1) % 1024 == 0, "missing full VM sample window")
    server = check_vm_system_server(samples, stride - 1)
    parents = set(re.findall(rb"init: \.\.\. started service 'zygote' has pid ([1-9]\d*)\b", samples))
    require(len(parents) == 1, "expected one sampled Zygote PID")
    child, events = server_fork(parents.pop(), log)
    require(child == server, "logcat and sampled system_server differ")
    return server, check_launch(samples, events, server, None, user_boot=True)


def check_vm_wake(samples, report, windows, identity, *, second=False):
    """Match both window dumps to the same user 0 task and processes."""
    from check_launch import check_keyguard, check_windows
    pids = set(re.findall(rb"init: \.\.\. started service 'vm-wake' has pid ([1-9]\d*)\b", samples))
    require(len(pids) == 1, "missing or repeated VM wake helper")
    pid = pids.pop()
    require(b"init: Service 'vm-wake' (pid " + pid + b") exited with status 0 oneshot" in samples,
            "VM wake helper did not exit cleanly")
    server, owners = identity
    rows = report.splitlines()
    if second:
        require(rows[:2] == [b"sleeping", b"asleep"], "missing second sleep evidence")
    else:
        require(len(rows) >= 2 and rows[0] == b"waiting"
                and re.fullmatch(rb"I/UserController *\( *" + server
                                 + rb"\): Finished processing BOOT_COMPLETED for u0", rows[1]),
                "wake did not wait for the observed user broadcast")
    markers = [b"sleeping" if second else b"waiting", b"MID4X10-awake", b"MID4X10-lock-check=ready", b"MID4X10-requested",
               b"MID4X10-wake-result=0", b"MID4X10-early-window-start", b"MID4X10-early-window-end", b"done"]
    require([row for row in rows if row in markers] == markers and rows[-1] == b"done"
            and len([row for row in rows if row.startswith(b"MID4X10-wake-result=")]) == 1,
            "incomplete VM wake sequence")
    first = b"\n".join(rows[rows.index(markers[5]) + 1:rows.index(markers[6])]) + b"\n"
    check_windows(first, *owners)
    check_windows(windows, *owners)
    check_keyguard(windows)


def check_animator_scale(report, expected):
    require(expected in ("0.0", "1.0") and report == expected.encode() + b"\n",
            "unexpected guest animator scale")


def inspect_vm_data(tmp, *, data_mib=1536, samples=None, wake=False, repeat=False, gesture=False,
                    animator_scale=None, codec=None, codec_surface=False, codec_chain=False):
    """Check a stopped machine's private overlay without touching its backing disk."""
    subprocess.run(["qemu-img", "check", "-q", "-f", "qcow2", "guest.qcow2"], cwd=tmp, check=True)
    subprocess.run(["qemu-img", "convert", "-f", "qcow2", "-O", "raw", "guest.qcow2", "disk.raw"],
                   cwd=tmp, check=True)
    from sd_guard import partition_table
    part = partition_table(tmp / "disk.raw")[2]
    require(part["start"] % 2048 == 0 and part["size"] == data_mib * 2048, "unexpected VM data extent")
    data = tmp / "data.raw"
    subprocess.run(["dd", "if=disk.raw", "of=data.raw", "bs=1M", f"skip={part['start'] // 2048}",
                    f"count={data_mib}", "conv=sparse,excl", "status=none"], cwd=tmp, check=True)
    require(data.stat().st_size == data_mib << 20, "short VM data copy")
    subprocess.run(["e2fsck", "-p", "-E", "journal_only", data], check=True, capture_output=True)
    print(f"VM data contains {vm_art_cache(data)}/42 APEX application cache files")
    check_vm_crashes(data)
    print("PASS no tombstones, ANR files or DropBox crash markers on the sampled VM data")
    if samples is not None:
        log = vm_logcat(data)
        identity = check_vm_user_boot(samples, log, wake=wake)
        print("PASS user 0 BOOT_COMPLETED, SystemUI startup, Launcher3 initial resume and search widget")
        print("Display 0 present failures in logcat:", log.count(b"present failed for display 0:"))
        if wake:
            from audit_image import Ext4
            from check_launch import check_wake_transition
            from monitor_slot import check_lvds_present
            check_wake_transition(log, *identity, repeat=repeat)
            check_lvds_present(log)
            fs = Ext4(data)
            check_vm_wake(samples, fs.contents("/local/tmp/wake.txt"),
                          fs.contents("/local/tmp/windows.txt", limit=4 << 20), identity)
            print("PASS focused Launcher3 and drawn status bar in both post-wake window dumps")
            if codec is not None:
                from check_codec_probe import check_install
                check_install(data, codec, log, surface=codec_surface, chain=codec_chain)
                print("PASS signed user APK in /data/app and four software AVC frames through EOS")
            if repeat:
                from check_launch import check_repeat_input
                times = check_repeat_input(log, *identity)
                print("Launcher input focus after each screen-on (guest seconds):", *times)
                check_vm_wake(samples, fs.contents("/local/tmp/repeat.txt"),
                              fs.contents("/local/tmp/repeat-windows.txt", limit=4 << 20), identity, second=True)
                print("PASS explicit second sleep and return to the same desktop")
                if gesture:
                    from check_launch import check_gesture, gesture_times
                    if animator_scale is not None:
                        check_animator_scale(fs.contents("/local/tmp/scale.txt"), animator_scale)
                        print("Guest animator duration scale:", animator_scale)
                    dumps = [fs.contents(f"/local/tmp/gesture-{stage}.txt", limit=4 << 20)
                             for stage in ("before", "apps", "return")]
                    transitions = gesture_times(log, *identity)
                    check_gesture(fs.contents("/local/tmp/gesture.txt"), dumps, identity[1])
                    print("Swipe and Back transition times (guest seconds):", *transitions)
                    print("PASS Launcher3 swipe to All Apps and Back on the same task")


def check_silead_tree(tree):
    from extract_touch import NAME
    node = "/i2c@2005a000/touchscreen@40"
    props = subprocess.check_output(["fdtget", "-p", tree, node], text=True).split()
    require(not {"compatible", "power-gpios", "reset-gpios", "touchscreen-inverted-x",
                 "touchscreen-inverted-y", "touchscreen-swapped-x-y"}.intersection(props),
            "unexpected Silead binding, GPIO or axis transform")
    for key, value in (("status", "disabled"), ("firmware-name", NAME)):
        require(subprocess.check_output(["fdtget", "-ts", tree, node, key], text=True).strip() == value,
                "unexpected Silead " + key)
    expected = {"reg": (0x40,), "interrupt-parent": cells(tree, "/pinctrl/gpio@2007c000", "phandle"),
                "interrupts": (2, 4), "silead,max-fingers": (5,), "touchscreen-size-x": (801,),
                "touchscreen-size-y": (481,), "polaroid,resume-power-word": ()}
    for key, value in expected.items():
        require(key in props and cells(tree, node, key) == value, "unexpected Silead " + key)


def check_power_tree(tree, simulated):
    monitor = "/power-monitor"
    bus = "/mid4x10-test-bus" if simulated else "/i2c@20072000"
    pmic = bus + "/pmic@34"

    def string(node, key):
        return subprocess.check_output(["fdtget", "-ts", tree, node, key], text=True).strip()

    require(string(monitor, "compatible") == "polaroid,mid4x10-power" and
            string(monitor, "status") == ("okay" if simulated else "disabled") and
            string(pmic, "compatible") == "x-powers,axp192" and cells(tree, pmic, "reg") == (0x34,) and
            cells(tree, monitor, "pmic") == cells(tree, pmic, "phandle"), "wrong AXP192 monitor binding")
    nodes = subprocess.check_output(["fdtget", "-l", tree, "/"], text=True).split()
    require(("mid4x10-test-bus" in nodes) == simulated, "unexpected PMIC bus")


def board_modules(build, touch, radio, *, silead=None, power=False, pmic_test=None, discharge=False, power_cycle=False):
    require(not (touch and silead), "choose board Silead or simulated touch")
    entries = input_modules(build, touch=touch or silead, touch_stock_cycle=bool(touch),
                            touch_driver_only=bool(silead), radio=radio, power=power, pmic_test=pmic_test,
                            discharge=discharge, power_cycle=power_cycle)
    if radio or silead or power:
        from monitor_slot import compact_radio_modules
        entries = compact_radio_modules(build, entries)
        if power:
            files = {path: data for path, _, data in entries}
            require(b"polaroid,mid4x10-power\0" in files["lib/modules/mid4x10_power.ko"],
                    "wrong AXP192 monitor")
            if pmic_test:
                bus = files["lib/modules/mid4x10_bus_test.ko"]
                require(b"linux,dummy-virt\0" in bus and b"/mid4x10-test-bus\0" in bus, "wrong PMIC test bus")
        if silead:
            driver = next(data for path, _, data in entries if path == "lib/modules/silead.ko")
            require(b"polaroid,resume-power-word\0" in driver and b"silead,max-fingers\0" in driver,
                    "missing board Silead driver properties")
        return entries
    return entries


def assemble(args, tmp):
    require(not args.store_uboot or args.selector_record, "stored U-Boot needs --selector-record")
    empty_slot = getattr(args, "empty_slot", False)
    dw_card = getattr(args, "dw_card", False)
    dw_gib = getattr(args, "dw_gib", 4)
    exact = getattr(args, "dw_sectors", None)
    data_mib = getattr(args, "dw_data_mib", 1536)
    if data_mib != 1536:
        from fit_sd_image import profile
        base, _ = profile(data_mib)
        require(exact is not None and exact > base, "4 GiB userdata needs sufficient --dw-sectors")
    if exact is not None:
        from fit_sd_image import check_sectors
        check_sectors(exact)
        require(dw_gib == 4 and dw_card and args.sd_idblock and args.alias_qemu,
                "sector count needs --dw-card, --sd-idblock and --alias-qemu without --dw-gib")
    require(dw_gib == 4 or (dw_gib == 8 and dw_card and args.sd_idblock and args.alias_qemu),
            "8 GiB requires --dw-card, --sd-idblock and --alias-qemu")
    dw_dma = getattr(args, "dw_dma", False)
    require(not dw_dma or dw_card, "DW DMA requires --dw-card")
    vm_keys = getattr(args, "dw_vm_keystore", False)
    require(not vm_keys or getattr(args, "dw_jitter", None), "VM keystore needs disposable --dw-jitter")
    services = getattr(args, "dw_services", False)
    require(not services or dw_card, "DW services require --dw-card")
    require(not dw_card or (not empty_slot and args.alias_qemu), "DW card requires --alias-qemu and a free slot")
    require(not empty_slot or args.alias_qemu, "empty slot requires --alias-qemu")
    lvds = getattr(args, "lvds", False)
    radio = getattr(args, "dw_radio", None)
    require(not radio or dw_card, "DW radio requires --dw-card")
    touch = getattr(args, "dw_touch", None)
    require(not touch or lvds, "DW touch requires --lvds")
    silead = getattr(args, "dw_silead", None)
    power = getattr(args, "dw_power", False)
    pmic_test = getattr(args, "dw_pmic_test", None)
    require(not power or radio, "board power requires --dw-radio")
    require(not pmic_test or (power and touch), "PMIC test requires --dw-power and disposable --dw-touch")
    require(not silead or dw_card, "board Silead requires --dw-card")
    require(not (touch and silead), "choose board Silead or simulated touch")
    vm_graphics = getattr(args, "dw_vm_graphics", False)
    vm_health = getattr(args, "dw_vm_health", False)
    require(not vm_health or (pmic_test and vm_keys and services and not vm_graphics),
            "VM Health needs --dw-pmic-test, --dw-services and --dw-vm-keystore without --dw-vm-graphics")
    vm_animation = getattr(args, "dw_vm_animation", False)
    vm_server = getattr(args, "dw_vm_system_server", False)
    vm_property = getattr(args, "dw_vm_boot_property", False)
    check_data = getattr(args, "dw_vm_check_data", False)
    require(not check_data or vm_property, "VM data check needs --dw-vm-boot-property")
    require(not vm_property or vm_server, "VM boot property needs --dw-vm-system-server")
    vm_render = getattr(args, "dw_vm_render", False)
    user_boot = getattr(args, "dw_vm_user_boot", False)
    wake = getattr(args, "dw_vm_wake", False)
    trace_path = getattr(args, "dw_vm_audio_trace", None)
    require(trace_path is None or wake, "audio trace needs --dw-vm-wake")
    repeat = getattr(args, "dw_vm_repeat", False)
    gesture = getattr(args, "dw_vm_gesture", False)
    install_codec = getattr(args, "dw_vm_install_codec", False)
    codec_surface = getattr(args, "dw_vm_codec_surface", False)
    codec_chain = getattr(args, "dw_vm_codec_chain", False)
    require(not (codec_chain and codec_surface), "choose one codec output mode")
    require(not codec_chain or install_codec, "Chain needs --dw-vm-install-codec")
    require(not codec_surface or install_codec, "Surface needs --dw-vm-install-codec")
    require(not install_codec or (wake and not repeat), "codec installation requires one --dw-vm-wake")
    animator_scale = getattr(args, "dw_vm_animator_scale", None)
    require(animator_scale is None or gesture, "animator scale needs --dw-vm-gesture")
    require(not gesture or repeat, "gesture needs --dw-vm-repeat")
    require(not repeat or wake, "repeat needs --dw-vm-wake")
    require(not wake or user_boot, "VM wake needs --dw-vm-user-boot")
    require(not user_boot or (check_data and vm_render), "user boot needs --dw-vm-check-data and --dw-vm-render")
    require(not vm_render or vm_graphics, "VM render node needs --dw-vm-graphics")
    require(not vm_server or vm_animation, "VM system server needs --dw-vm-animation")
    require(not vm_animation or vm_graphics, "VM animation needs --dw-vm-graphics")
    require(not vm_graphics or (vm_keys and lvds), "VM graphics needs --dw-vm-keystore and --lvds")
    require(not lvds or (args.single_bank and dw_card and args.store_uboot and args.sd_idblock),
            "LVDS requires single bank, DW card, stored U-Boot and SD ID block")
    block = None
    if args.sd_idblock:
        from sd_idblock import build as build_idblock
        require(args.store_uboot, "SD ID block requires --store-uboot")
        block = build_idblock(*args.sd_idblock)
    check_system(args.system)
    codec = None
    if install_codec:
        from audit_image import CODEC2_AIDL, codec2_properties
        from prepare_vm_copy import CODEC_PATH, WAKE_PATH, codec_script, software_guest, wake_script
        fs = software_guest(args.system)
        require(codec2_properties(fs) == [CODEC2_AIDL], "missing or conflicting AIDL Codec2 selection")
        require(fs.contents(WAKE_PATH) == wake_script() + codec_script(surface=codec_surface, chain=codec_chain),
                "missing VM install script")
        codec = fs.contents(CODEC_PATH)
    kernel, _ = check_build(args.build)
    # Archived alias-machine experiments use older kernels with automatic reset.
    check_panic_stop = check_panic_policy(kernel, alias_vm=bool(args.alias_qemu))
    init = read_local(args.product / "ramdisk/init", 8 * MIB)
    entry = android_entry(init)
    record = tmp / "android.parm"
    record.write_bytes(android_record(read_local(args.parm, 4096)))
    options = argparse.Namespace(build=args.build, product=args.product, boot=args.boot,
                                 recovery=args.recovery, stock_dtb=args.stock_dtb, stock_layout=record,
                                 selector=args.selector, full_ram=True, firmware_banks=True,
                                 boot_cpu_only=True, bootconfig=True, metadata=True, data_mib=data_mib,
                                 compact=data_mib == 4096,
                                 # Module loading exceeds the default devkmsg burst before UUID discovery.
                                 sd_guard=True, single_bank=args.single_bank, lvds=lvds,
                                 vm_kmsg=vm_keys or bool(radio or silead),
                                 vm_render=vm_render, vm_touch=bool(touch), vm_pmic=bool(pmic_test), sd_sectors=exact)
    modules = board_modules(args.build, touch, radio, silead=silead, power=power,
                            pmic_test=pmic_test, discharge=vm_health == "discharge", power_cycle=vm_health == "cycle")
    card, zimage, blob, _ = pack_card(options, tmp, args.system, modules,
                                        selector_record=args.selector_record)
    uid = str(UUID(partition_table(card)[0]["uuid"]))
    payload = first_stage(init, extra=modules, sd=True, metadata=True, sd_guard_uuid=uid, sd_sectors=exact,
                          **guard_layout(card))
    verify_slot(kernel, payload, uid, read_local(zimage, BOOT), blob)
    live = []
    control = None
    fallback = args.single_bank and args.sd_idblock is not None

    def continue_reset(cpu, code):
        from stock_clocks import configure
        from stock_relocation import exercise
        configure(cpu)
        live.append(exercise(cpu, code, 0x33313043, single_bank=True, live_mini=True))

    if args.store_uboot:
        with card.open("r+b") as disk:
            expected = populate_uboot(disk, args.selector, args.store_uboot, idblock=block)
        if exact is not None or dw_gib == 8:
            from fit_sd_image import fit
            card.chmod(0o400)
            if exact is not None:
                # The same guard, UUID, extents and payloads, one C_SIZE unit off.
                control = tmp / "wrong-capacity.raw"
                adjacent = exact + 1024 if exact < (32 << 21) else exact - 1024
                fit(card, control, adjacent, data_mib=data_mib)
            fitted = tmp / "expanded.raw"
            fit(card, fitted, exact or (dw_gib << 21), data_mib=data_mib)
            card = fitted
        with card.open("rb") as disk:
            loader = replay_stored(disk, args.store_uboot, expected,
                                   on_reset=continue_reset if args.single_bank else None,
                                   on_fallback=continue_reset if fallback else None)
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
    cpu = run(args.monitor, args.selector, relocate=True, sd_payload=loader, single_bank=args.single_bank)
    # Keep the packed board tree unchanged before the firmware fixups.
    tree = (tmp / "sd.dtb").read_bytes()

    def linux_entry(vm):
        jumps = []
        values = relocate(loader, tree, move=False, ramdisk_size=len(blob),
                          prepare=lambda fdt: fdt, parameter=parameter, storage=storage,
                          excluded=None if args.single_bank else (TRUST_BASE, TRUST_SIZE),
                          single_bank=args.single_bank, on_entry=jumps.append,
                          relocated=(vm, kernel, blob), sd_image=card, selector_record=args.selector_record)
        require(jumps == [(0, 3066, 0x65600000, 0x6594eb34, 0x62000000)] and
                values[:2] == (0x65600000, 0x65bf0000), "unexpected board Linux entry")
        return values, jumps

    (r2, base, result), jumps = linux_entry(cpu)
    if args.single_bank and args.store_uboot:
        require(len(live) == (2 if fallback else 1), "missing MiniLoader continuation")
        for session in live:
            require(linux_entry(session) == ((r2, base, result), jumps),
                    "MiniLoader and virtual monitor disagree at Linux entry")
        if fallback:
            print("PASS matching Linux handoff after eMMC timeout and three failed SD copies")
        print("PASS identical Linux registers, ramdisk base and DTB from MiniLoader and virtual monitor")
    handoff = tmp / "handoff.dtb"
    handoff.write_bytes(result)
    line = check_tree(handoff, uid, single_bank=args.single_bank)
    if silead:
        check_silead_tree(handoff)
        print("PASS Silead firmware name, axes and disabled I2C device at Linux entry")
    if power:
        check_power_tree(handoff, bool(pmic_test))
    if radio:
        check_radio_power(args.stock_dtb, handoff)
        print("PASS radio power, SDIO and UART disabled at Linux entry")
    if lvds:
        from sd_panel import check_panel
        check_panel(handoff)
        print("PASS LVDS graph, VOP IOMMU and logo reservation at Linux entry")
    for field, value in (("start", base), ("end", base + len(blob))):
        require(cells(handoff, "/chosen", "linux,initrd-" + field) == (value,), "wrong initrd extent")

    # Keep the byte-identical board tree even for the optional IRQ test.
    syms = symbols(args.build / "vmlinux")
    image = read_local(args.build / "arch/arm/boot/Image", 32 * MIB)
    if args.alias_qemu:
        gic_tree(handoff, args.stock_dtb, False)
        check_timer(handoff)

    def boot(mode, *, negative=None, test_card=None):
        active = mode and dw_card
        case = "accept" if active else "missing-card" if mode else None
        if negative:
            case = negative
        dw_mode = "services" if services else "mounts"
        if getattr(args, "dw_jitter", None):
            dw_mode = "vm-keystore" if vm_keys else "jitter"
        if vm_health:
            dw_mode = "vm-health-" + vm_health
        if vm_graphics:
            dw_mode = "vm-animation" if vm_animation else "vm-graphics"
        if vm_server:
            dw_mode = "vm-boot-property" if vm_property else "vm-system-server"
            if check_data:
                dw_mode = "vm-wake" if wake else "vm-check-data"

        samples = b""

        def audit_snapshot(directory):
            require(not user_boot or samples is not None, "missing VM console")
            inspect_vm_data(directory, data_mib=data_mib, samples=samples if user_boot else None,
                            wake=wake, repeat=repeat, gesture=gesture, animator_scale=animator_scale,
                            codec=codec, codec_surface=codec_surface, codec_chain=codec_chain)

        def observe_board(sock):
            nonlocal samples
            trace = nullcontext()
            if active and not negative and trace_path is not None:
                from vm_audio_sched import AudioTrace
                trace = AudioTrace(args.build / "vmlinux", trace_path)
            with trace as audio_trace:
                samples = observe(
                    sock, syms, base, blob, False, mib=1024, uid=uid, trust_gap=not args.single_bank,
                    trust_nomap=args.single_bank, remap=mode, timer=mode is True,
                    pid1=mode is True, boot_cpu_only=True, guard_case=case, entry=entry if active else None,
                    fdt_reservation=(r2, len(result) - 128), board_cmdline=line,
                    check_panic_stop=check_panic_stop, dw_touch=active and bool(touch), dw_radio=active and bool(radio),
                    dw_silead=active and bool(silead),
                    dw_power=("test" if pmic_test else "board") if active and power else None,
                    empty_slot=bool(mode and empty_slot), dw_mode=dw_mode if active else None,
                    lvds=active and lvds, dw_dma=active and dw_dma, vm_render=active and vm_render,
                    audio_trace=audio_trace, dw_gib=dw_gib,
                    dw_sectors=adjacent if negative == "wrong-capacity" else exact)

        decompress(jumps[0][4], kernel, r2, image, result, external_ramdisk=(base, blob),
                   memory_mib=1536, loader_regs=jumps[0], after_image=observe_board,
                   alias_qemu=args.alias_qemu, gic_alias=mode is True,
                   empty_slot=bool(mode and empty_slot), dw_card=test_card if negative else card if active else None,
                   lvds=active and lvds, dw_dma=active and dw_dma, dw_data_mib=data_mib,
                   after_snapshot=audit_snapshot if active and check_data and not negative else None,
                   cpus=2 if args.alias_qemu else 1, cntfrq=RATE if args.alias_qemu else None)

    def image_digest():
        with card.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").digest()

    if args.alias_qemu:
        boot(False)
        if dw_card:
            before = image_digest()
        try:
            if control is not None:
                from sd_guard import changed_card
                boot(True, negative="wrong-capacity", test_card=control)
                boot(True, negative="wrong-data-uuid", test_card=changed_card(card, tmp, uid, part=3))
            boot(True)
        finally:
            if dw_card:
                require(image_digest() == before, "DW guest changed the backing image")
                amount = f"{exact} sectors" if exact else f"{dw_gib} GiB"
                print(f"PASS all {amount} unchanged after SD snapshot")
    else:
        boot(None)
    return card


def build(args):
    output = args.output
    parent = output.parent.resolve(strict=True)
    require(parent.is_dir() and not parent.is_relative_to(Path(__file__).resolve().parents[1]),
            "choose a private directory outside the repository")
    require(not output.exists() and not output.is_symlink(), "expected a new private output")
    with tempfile.TemporaryDirectory(dir=parent) as directory:
        jitter = getattr(args, "dw_jitter", None)
        if jitter:
            require(args.dw_services and args.dw_card and args.alias_qemu,
                    "jitter requires a DW services guest")
            check_system(args.system)
            script = Path(__file__).resolve().parent / "ram/build-jitter-init.sh"
            subprocess.run(["bash", script, *(p.resolve() for p in jitter), args.system.resolve()],
                           cwd=directory, check=True)
            args = argparse.Namespace(**vars(args))
            args.system = Path(directory) / "jitter/system.raw"
        card = assemble(args, Path(directory))
        if getattr(args, "dw_touch", None):
            print("Discarding QEMU-only touch image")
            return
        if jitter:
            print("Discarding QEMU-only jitter image")
            return
        card.chmod(0o400)
        os.link(card, output)
    print("PASS private guarded SD layout and simulated board handoff. BootROM and hardware untested.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dw-jitter", nargs=2, type=Path, metavar=("AOSP", "LIBRARY"),
                        help="test an in-process jitter source in DW services, never export the image")
    parser.add_argument("--dw-data-mib", type=int, choices=(1536, 4096), default=1536,
                        help="create fresh Android userdata (4096 requires --dw-sectors)")
    sizes = parser.add_mutually_exclusive_group()
    sizes.add_argument("--dw-sectors", type=int, help="bind PID 1 to an exact larger SD sector count")
    sizes.add_argument("--dw-gib", type=int, choices=(4, 8), default=4,
                        help="disk size for both the stored loader rehearsal and DW guest")
    parser.add_argument("--dw-vm-audio-trace", type=Path, metavar="PRIVATE_JSONL",
                        help="sample the ARM guest audioserver run queue during --dw-vm-wake")
    parser.add_argument("--dw-vm-animator-scale", choices=("0.0", "1.0"),
                        help="require the expected animator setting for --dw-vm-gesture")
    parser.add_argument("--dw-vm-gesture", action="store_true",
                        help="require stable Launcher3 All Apps and return after --dw-vm-repeat")
    parser.add_argument("--dw-vm-repeat", action="store_true",
                        help="require a second sleep and wake with --dw-vm-wake and --vm-repeat")
    parser.add_argument("--dw-vm-codec-chain", action="store_true",
                        help="require the installed AVC probe to verify all 32 dependent pictures")
    parser.add_argument("--dw-vm-codec-surface", action="store_true",
                        help="require the installed AVC probe to verify all four frames by PixelCopy")
    parser.add_argument("--dw-vm-install-codec", action="store_true",
                        help="verify the installed test APK and software AVC decode after --dw-vm-wake")
    parser.add_argument("--dw-vm-wake", action="store_true",
                        help="require two post-wake desktop samples on a fresh --vm-wake guest")
    parser.add_argument("--dw-vm-user-boot", action="store_true",
                        help="check the initial Launcher3 resume and user 0 broadcast in VM logcatd files")
    parser.add_argument("--dw-vm-check-data", action="store_true",
                        help="check the discarded VM data copy for native crashes, ANRs and DropBox failures")
    parser.add_argument("--dw-vm-boot-property", action="store_true",
                        help="require normal animation exit and the init boot property in the software HAL VM")
    parser.add_argument("--dw-vm-render", action="store_true",
                        help="enable the test render node only in the disposable LVDS VM")
    parser.add_argument("--dw-vm-system-server", action="store_true",
                        help="extend --dw-vm-animation through system_server power and health HAL lookups")
    parser.add_argument("--dw-vm-animation", action="store_true",
                        help="extend --dw-vm-graphics to 105 samples and require SurfaceFlinger to start bootanim")
    parser.add_argument("--dw-vm-graphics", action="store_true",
                        help="follow --dw-vm-keystore through graphics HAL lookups and Zygote on LVDS")
    parser.add_argument("--dw-vm-health", choices=("charge", "discharge", "cycle"),
                        help="check the Health HAL battery sample in the disposable AXP192 guest")
    parser.add_argument("--dw-vm-keystore", action="store_true",
                        help="require the disposable AOSP software HALs and a successful earlyBootEnded with --dw-jitter")
    parser.add_argument("--dw-services", action="store_true",
                        help="continue DW card boot beyond second-stage exec and fail on service crashes")
    parser.add_argument("--dw-power", action="store_true", help="load the AXP192 monitor with --dw-radio")
    parser.add_argument("--dw-pmic-test", type=Path, metavar="BUS_MODULE",
                        help="simulate AXP192 on the disposable --dw-touch image")
    parser.add_argument("--dw-radio", type=Path, metavar="RADIO_PRIVATE",
                        help="pack private radio firmware and verify driver loads with SDIO and UART disabled")
    parser.add_argument("--dw-silead", type=Path, metavar="FIRMWARE",
                        help="include the board Silead module and private firmware without an I2C test peer")
    parser.add_argument("--dw-touch", type=Path, metavar="FIRMWARE",
                        help="exercise Silead resume in a disposable LVDS VM, never export the image")
    parser.add_argument("--lvds", action="store_true",
                        help="enable the experimental Polaroid VOP, IOMMU, LVDS and backlight")
    parser.add_argument("--dw-dma", action="store_true",
                        help="trace a PL330 transfer while mounting the DW card in QEMU")
    parser.add_argument("--dw-card", action="store_true",
                        help="read the temporary board image via the emulated DesignWare SD host")
    parser.add_argument("--empty-slot", action="store_true",
                        help="require the emulated GPIO2 and empty DesignWare SD host during the IRQ test")
    parser.add_argument("--alias-qemu", type=Path,
                        help="compare unmapped and aliased RK3126 IRQ registers with a private QEMU build")
    parser.add_argument("--selector-record", action="store_true",
                        help="include the SD selector record required by the optional boot stages")
    parser.add_argument("--single-bank", action="store_true",
                        help="reserve the test OP-TEE range in DT with a single 1 GiB firmware bank")
    parser.add_argument("--sd-idblock", type=Path, nargs=2, metavar=("RKDEV_SRC", "MINI_LOADER"),
                        help="include the pinned normal SD boot block in a private diagnostic only")
    parser.add_argument("--store-uboot", type=Path, metavar="RKBIN_INPUTS",
                        help="include verified private U-Boot copies and replay the pinned MiniLoader reads")
    for name in ("build", "product", "system", "stock_dtb", "boot", "recovery",
                 "parm", "selector", "monitor", "output"):
        parser.add_argument(name, type=Path)
    build(parser.parse_args())
