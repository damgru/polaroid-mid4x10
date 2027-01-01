#!/usr/bin/env python3
"""Exercise Android first-stage mount and switch_root on a temporary virtio disk or GPT SD card."""
import argparse
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
from uuid import uuid4

if __package__:
    from . import sd_card, second_stage
    from .build import archive
    from .smoke import run_guest
else:
    import sd_card, second_stage
    from build import archive
    from smoke import run_guest


FSTAB = b"/dev/block/vda /system ext4 ro,noatime wait,first_stage_mount\n"


RADIO_MODULES = (
    ("axp192/mid4x10_gpio.ko", ()),
    ("lib/crypto/libarc4.ko", ()),
    ("lib/crc/crc-ccitt.ko", ()),
    ("drivers/bluetooth/btrtl.ko", ()),
    ("drivers/bluetooth/hci_uart.ko", ("btrtl.ko", "crc-ccitt.ko")),
    ("drivers/staging/rtl8723bs/r8723bs.ko", ("libarc4.ko",)),
)


def radio_firmware(directory):
    import extract_wifi
    from .rtl_vq0 import pair
    from check_stock import read_local
    db = read_local(directory / "regulatory.db", 1024 * 1024)
    signature = read_local(directory / "regulatory.db.p7s", 65536)
    nic = extract_wifi.load(directory / "rtlwifi")
    fw, config = pair(directory / "rtl_bt")
    return [("lib/firmware/regulatory.db", 0o100400, db),
            ("lib/firmware/regulatory.db.p7s", 0o100400, signature),
            ("lib/firmware/rtlwifi", 0o40755, b""),
            ("lib/firmware/rtlwifi/" + extract_wifi.NAME, 0o100400, nic),
            ("lib/firmware/rtl_bt", 0o40755, b""),
            ("lib/firmware/rtl_bt/rtl8723bs_fw.bin", 0o100400, fw),
            ("lib/firmware/rtl_bt/rtl8723bs_config.bin", 0o100400, config)]


def hwsim_options(long_probe=False, slow_guest=False):
    if long_probe and slow_guest:
        raise ValueError("Choose only one hwsim timing profile")
    if slow_guest:
        # At 300 TU per beacon, tolerate 15.36 s before probing the guest AP.
        return "beacon_loss_count=50 probe_wait_ms=15000"
    return "probe_wait_ms=3000" if long_probe else ""


def input_modules(build, *, stream=False, touch=None, radio=None, check_radio=False, audio_loopback=False,
                  wifi_hwsim=False, bluetooth_vhci=False, virtio_rng=False, touch_once=False, sensor_pose=None,
                  usb_dummy=False, touch_resume=False, builtin_rng=False, touch_fault=False,
                  touch_stock_cycle=False, touch_driver_only=False, power=False, pmic_test=None,
                  discharge=False, power_cycle=False, hwsim_long_probe=False, hwsim_slow_guest=False,
                  camera_cif=False, camera_capture=None, camera_clock=False):
    timing = hwsim_options(hwsim_long_probe, hwsim_slow_guest)
    if timing and not wifi_hwsim:
        raise ValueError("The diagnostic probe interval requires hwsim")
    if power_cycle and (discharge or not pmic_test):
        raise ValueError("Power cycle requires a virtual PMIC starting on external power")
    if discharge and not pmic_test:
        raise ValueError("Discharge simulation requires a virtual PMIC")
    if pmic_test and not (power and touch_stock_cycle):
        raise ValueError("PMIC test needs disposable touch guest and power monitor")
    if touch_driver_only and (not touch or touch_once or touch_resume or touch_fault or touch_stock_cycle):
        raise ValueError("Board touch needs firmware without simulated input")
    if sensor_pose is not None and (not stream or type(sensor_pose) is not int or not 1 <= sensor_pose <= 6):
        raise ValueError("Expected virtual sensor stream and pose 1..6")
    if touch_stock_cycle and (not touch or touch_once or touch_resume or touch_fault):
        raise ValueError("Stock touch cycle needs firmware and no gesture options")
    if touch_fault and not touch_resume:
        raise ValueError("touch reset failure requires resume test")
    if touch_resume and not touch_once:
        raise ValueError("Touch resume requires one-shot input")
    if touch_once and not touch:
        raise ValueError("Host-triggered touch requires verified firmware")
    if check_radio and not radio:
        raise ValueError("Radio readback requires firmware")
    if (wifi_hwsim or bluetooth_vhci) and radio:
        raise ValueError("Simulated and board radio modules are mutually exclusive")
    if (camera_capture or camera_clock) and not camera_cif:
        raise ValueError("Camera capture needs virtual CIF")
    if not any((camera_cif, stream, touch, power, radio, audio_loopback, wifi_hwsim, bluetooth_vhci, virtio_rng, usb_dummy)):
        return []
    entries = [("lib", 0o40755, b""), ("lib/modules", 0o40755, b"")]
    modules, options, dependencies = [], [], []

    def add(path, args="", *, deps=(), load=True):
        source = build / path
        entries.append(("lib/modules/" + source.name, 0o100644, source.read_bytes()))
        dependencies.append(f"{source.name}:" + "".join(" " + d for d in deps) + "\n")
        if load:
            modules.append(source.name)
        if args:
            options.append(f"options {source.stem} {args}\n")

    if camera_cif:
        if camera_capture:
            add(camera_capture.resolve() / "vkms.ko")
        add("camera/mid4x10_gc0329.ko")
        add("camera/mid4x10_camera_test.ko", "live=1 autostream=1" if camera_capture or camera_clock else "live=1")
    if virtio_rng:
        if not builtin_rng:
            add("virt-rng/rng-core.ko", load=False)
        add("virt-rng/virtio-rng.ko", deps=() if builtin_rng else ("rng-core.ko",))
    if usb_dummy:
        add("drivers/usb/gadget/udc/dummy_hcd.ko")
    if audio_loopback:
        # Keep the virtual card out of normal boots. libmodprobe loads the timer first.
        add("sound/core/snd-timer.ko", load=False)
        add("sound/drivers/snd-aloop.ko", "index=0 pcm_substreams=1", deps=("snd-timer.ko",))
    if wifi_hwsim:
        add("lib/crypto/libarc4.ko", load=False)
        add("crypto/ccm.ko")
        add("net/mac80211/mac80211.ko", timing,
            deps=("libarc4.ko",), load=False)
        add("drivers/net/wireless/virtual/mac80211_hwsim.ko", "radios=2", deps=("mac80211.ko",))
    if bluetooth_vhci:
        add("drivers/bluetooth/hci_vhci.ko")
    if power:
        if pmic_test:
            if pmic_test.name != "mid4x10_bus_test.ko" or pmic_test.is_symlink():
                raise ValueError("expected virtual PMIC bus")
            add(pmic_test.resolve(), "cycle=1" if power_cycle else "discharge=1" if discharge else "")
        add("axp192/mid4x10_power.ko")
    if touch or radio:
        entries.append(("lib/firmware", 0o40755, b""))
    if radio:
        entries.extend(radio_firmware(radio))
        for path, deps in RADIO_MODULES:
            # libmodprobe resolves support modules through modules.dep.
            add(path, deps=deps, load=bool(deps) or path.startswith("axp192/"))
        if check_radio:
            add("radio-test/mid4x10_radio_test.ko")
    if stream:
        from .input_params import ladder
        params = ladder(build / "rk3126-midb147pce51-sd.dtb")
        add("input-test/mid4x10_input_test.ko", params + f" pose={sensor_pose or 5}")
    if touch:
        import extract_touch
        table = extract_touch.read_local(touch, 39072)
        extract_touch.validate(table)
        entries.extend([("lib/firmware/silead", 0o40755, b""),
                        ("lib/firmware/silead/" + extract_touch.NAME, 0o100400, table)])
        add("drivers/input/touchscreen/silead.ko")
        if not touch_driver_only:
            trigger = "qmp_once=1" if touch_once else "replay=1"
            if touch_stock_cycle:
                trigger = "stock_resume=1 resume_test=1 resume_fault=1"
            add("touch-test/mid4x10_touch_test.ko", trigger + (" resume_test=1" if touch_resume else "")
                + (" resume_fault=1" if touch_fault else ""))
    return entries + [
        ("lib/modules/modules.dep", 0o100644, "".join(dependencies).encode()),
        ("lib/modules/modules.load", 0o100644, "".join(m + "\n" for m in modules).encode()),
        ("lib/modules/modules.options", 0o100644, "".join(options).encode())]


def verify_radio(log):
    def loaded(name):
        return log.find(b"Loaded kernel module /lib/modules/" + name.encode())

    checked = log.find(b"MID4X10: RTL8723BS NIC and VQ0 firmware readback passed")
    database = log.find(b"MID4X10: cfg80211 regulatory database lookup passed")
    if b"failed to load regulatory.db" in log or b"loaded regulatory.db is malformed" in log or not 0 <= database < checked:
        raise ValueError("Missing or invalid regulatory database")
    if not 0 <= checked < loaded("mid4x10_radio_test.ko") < log.find(b"Switching root"):
        raise ValueError("Missing first-stage RTL8723BS firmware readback")
    verify_radio_modules(log[:checked])


def verify_radio_modules(log):
    loaded_at = {}
    for match in re.finditer(rb"Loaded kernel module /lib/modules/([\w-]+\.ko)(?=[\r\n\0]|$)", log):
        name = match[1].decode("ascii")
        loaded_at.setdefault(name, []).append(match.start())

    def loaded(name):
        positions = loaded_at.get(name, [])
        return positions[0] if len(positions) == 1 else -1

    for path, deps in RADIO_MODULES:
        pos = loaded(Path(path).name)
        if pos < 0 or any(not 0 <= loaded(dep) < pos for dep in deps):
            raise ValueError(f"Missing or misordered radio module: {path}")


def verify_touch(log):
    driver = log.find(b"Loaded kernel module /lib/modules/silead.ko")
    fixture = log.find(b"Loaded kernel module /lib/modules/mid4x10_touch_test.ko")
    client = re.search(rb"Service 'exec [0-9]+ \(/system/bin/mid4x10-touch-test\)' "
                       rb"\(pid [0-9]+\) exited with status 0 ", log)
    start = re.search(rb"SVC_EXEC service 'exec [0-9]+ \(/system/bin/mid4x10-touch-test\)' "
                      rb"pid ([0-9]+) \(uid 2000 gid 2000\+1 context u:r:shell:s0\) started", log)
    if (not start or not client or b"(pid " + start[1] + b")" not in client[0] or
            not 0 <= driver < fixture < start.start() < client.start() < log.find(b"Received sys.powerctl='reboot'")):
        raise ValueError("Missing Silead driver, virtual controller or successful multitouch reader")


def first_stage(init, *, sd=False, extra=(), metadata=False, sd_guard_uuid=None, sd_extents=None,
                sd_sectors=None, sd_uuids=None):
    if (sd_extents is not None or sd_sectors is not None or sd_uuids is not None) and sd_guard_uuid is None:
        raise ValueError("SD geometry needs a guarded boot UUID")
    if sd_guard_uuid is not None:
        if not (sd and metadata):
            raise ValueError("SD guard needs the Android GPT SD profile")
        from sd_guard import build
        extra = [("init.android", 0o100755, init), *extra]
        init = build(sd_guard_uuid, extents=sd_extents, sectors=sd_sectors, uuids=sd_uuids)
    if metadata and not sd:
        raise ValueError("metadata requires a GPT SD image")
    sd_fstab = sd_card.PRODUCT_FSTAB if metadata else sd_card.FSTAB
    dirs = ("sys", "mnt", "debug_ramdisk", "second_stage_resources", "system")
    return archive(init, [(d, 0o40755, b"") for d in dirs] +
                   [("fstab.mid4x10" if sd else "fstab.virt", 0o100644, sd_fstab if sd else FSTAB)] + list(extra))


def vendor_labels(root):
    contexts = root / "vendor/etc/selinux/vendor_file_contexts"
    mapping = (sd_card.BOARD / "sepolicy/vendor/file_contexts").read_bytes()
    existing = [line.split() for line in contexts.read_bytes().splitlines()]
    with contexts.open("ab") as output:
        for line in mapping.splitlines():
            definitions = [fields for fields in existing if fields[:1] == line.split()[:1]]
            if definitions and definitions != [line.split()]:
                raise ValueError("Conflicting board device contexts")
            if not definitions:
                output.write(b"\n" + line + b"\n")


def compile_probe(system, aosp, name, source, extra=()):
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948/bin/clang"
    libc = aosp / "bionic/libc"
    probe = system / "bin" / name
    subprocess.run([clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
                    "-mthumb", "-fPIE", "-pie", "-nostdlib", "-fuse-ld=lld",
                    "-Wl,--dynamic-linker=/system/bin/linker", "-Oz", "-nostdlibinc",
                    "-isystem", libc / "include", "-isystem", libc / "kernel/uapi",
                    "-isystem", libc / "kernel/uapi/asm-arm", "-isystem", libc / "kernel/android/uapi",
                    Path(__file__).with_name(source), *extra, system / "lib/bootstrap/libc.so",
                    "-o", probe], check=True)
    probe.chmod(0o755)


def enable_zram(root, product, aosp):
    board = Path(__file__).resolve().parents[1] / "android/mid4x10"
    system = root / "system"
    for name in ("etc/fstab.mid4x10.zram", "etc/init/mid4x10-zram.rc"):
        (system / name).write_bytes((board / Path(name).name).read_bytes())
        (system / name).chmod(0o644)
    # No APEX activation on this test disk. Use the product APEX linker with local Bionic libs.
    (system / "bin/linker").write_bytes((product / "apex/com.android.runtime/bin/linker").read_bytes())
    (system / "bin/linker").chmod(0o755)
    for lib in (system / "lib/bootstrap").glob("*.so"):
        destination = system / "lib" / lib.name
        destination.write_bytes(lib.read_bytes())
        destination.chmod(0o644)
    if (product / "system/bin/mkswap").readlink() != Path("toybox"):
        raise ValueError("Expected the product mkswap toybox applet")
    (system / "bin/mkswap").symlink_to("toybox")
    compile_probe(system, aosp, "mid4x10-swap-test", "swap_probe.c")
    rc = system / "etc/init/hw/init.rc"
    reboot = "    setprop sys.powerctl reboot"
    data = rc.read_text()
    if data.count(reboot) != 1:
        raise ValueError("Expected one coldboot reboot action")
    rc.write_text(data.replace(reboot, """    trigger post-fs
    trigger early-boot
    trigger mid4x10-test-done

on mid4x10-test-done
    exec -- /system/bin/mid4x10-swap-test
    setprop sys.powerctl reboot"""))


def populate(root, product, policy, aosp, *, zram=False, sd=False):
    for name in ("dev", "proc"):
        (root / name).mkdir()
    for name, mode, data in second_stage.entries(product, policy, aosp, system_disk=True, toybox=zram):
        if name == "etc":
            continue
        if name == "etc/cgroups.json":
            name = "system/etc/cgroups.json"
        if name.endswith("_contexts"):
            partition = name.rsplit("_", 2)[0]
            if partition == "plat":
                partition = "system"
            name = f"{partition}/etc/selinux/{name}"
            (root / name).parent.mkdir(parents=True, exist_ok=True)
        path = root / name
        if stat.S_ISDIR(mode):
            path.mkdir()
        elif stat.S_ISLNK(mode):
            path.symlink_to(data.decode())
            continue
        else:
            path.write_bytes(data)
        path.chmod(stat.S_IMODE(mode))
    profiles = aosp / "system/core/libprocessgroup/profiles/task_profiles.json"
    (root / "system/etc/task_profiles.json").write_bytes(profiles.read_bytes())
    (root / "etc").symlink_to("system/etc")
    fstab = "fstab.mid4x10" if sd else "fstab.virt"
    (root / "system/etc" / fstab).write_bytes(sd_card.FSTAB if sd else FSTAB)
    if sd or zram:
        vendor_labels(root)
    if zram:
        enable_zram(root, product, aosp)
    if sd:
        storage = "mid4x10-storage.rc"
        (root / "system/etc/init" / storage).write_bytes((sd_card.BOARD / storage).read_bytes())
        (root / "system/etc/init" / storage).chmod(0o644)
        rc = root / "system/etc/init/hw/init.rc"
        event = "    trigger early-boot" if zram else "    setprop sys.powerctl reboot"
        # Queue reboot in a separate action so it cannot preempt the mount.
        next_action = event if zram else "    trigger sd-test-done\n\non sd-test-done\n" + event
        rc.write_text(rc.read_text().replace(event, """    trigger late-fs
    trigger post-fs-data
""" + next_action) + """
on post-fs-data
    restorecon /data
    mkdir /data/system 0775 system system encryption=None

on post-fs-data && property:ro.boot.mid4x10_readback=sd-next
    copy /data/system/mid4x10-test /data/system/mid4x10-previous

on post-fs-data
    write /data/system/mid4x10-test ${ro.boot.mid4x10_readback:-sd-ok}
""")
    # The host may have a restrictive umask. Keep the guest paths searchable.
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink() and path.is_dir():
            path.chmod(0o755)


def build_fuse(system, aosp):
    fuse = aosp / "external/libfuse"
    # Match Soong's zero initialization. The AOSP 17 fuse_reply_entry path
    # consults a local bpf_fd before filling the optional extended reply.
    flags = ["-D_FILE_OFFSET_BITS=64", "-DFUSE_USE_VERSION=317", '-DFUSERMOUNT_DIR="/system/bin"',
             "-I", fuse / "include", "-I", fuse / "lib", "-Wno-incompatible-pointer-types",
             "-Wno-uninitialized-const-pointer", "-ffunction-sections", "-Wl,--gc-sections",
             "-ftrivial-auto-var-init=zero"]
    sources = re.findall(r'^        "(lib/[a-z_./]+[.]c)",$', (fuse / "Android.bp").read_text(), re.M)
    if "lib/fuse_lowlevel.c" not in sources:
        raise ValueError("Missing AOSP libfuse sources")
    compile_probe(system, aosp, "mid4x10-fuse-server", "fuse_server.c",
                  [*flags, "-I", aosp / "external/selinux/libselinux/include",
                   *(fuse / src for src in sources), system / "lib/libdl.so", system / "lib/libselinux.so"])
    compile_probe(system, aosp, "mid4x10-fuse-client", "fuse_client.c")


def enable_accounting(system, aosp):
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948"
    compile_probe(system, aosp, "mid4x10-accounting", "accounting_probe.cpp", [
        "-std=c++20", "-nostdinc++", "-fno-exceptions", "-fno-rtti",
        "-I", clang / "android_libc++/platform/arm/include/c++/v1",
        "-I", clang / "include/c++/v1",
        "-I", aosp / "system/unwinding/libunwindstack/include",
        system / "lib/libunwindstack.so", system / "lib/libc++.so"])
    rc = system / "etc/init/hw/init.rc"
    rc.write_text(rc.read_text() + """
on early-boot
    exec u:r:shell:s0 shell shell -- /system/bin/mid4x10-accounting
""")


def enable_sqlite(system, aosp, obj):
    from ram.mesa_files import dependencies
    # The checkout's old prebuilt i18n APEX lacks ucol_setStrength_android.
    # Limit current platform ICU to the SQLite process.
    directory = system / "lib/sqlite"
    directory.mkdir()
    directory.chmod(0o755)
    arch = "android_arm_armv7-a-neon_cortex-a7"
    apex = arch + "_shared_apex10000"
    icu = obj / "external/icu"
    for source in (obj / "external/sqlite/dist/libsqlite" / (arch + "_shared") / "libsqlite.so",
                   icu / "icu4c/source/common/libicuuc" / apex / "libicuuc.so",
                   icu / "icu4c/source/i18n/libicui18n" / apex / "libicui18n.so"):
        dependencies(source)
        dest = directory / source.name
        dest.write_bytes(source.read_bytes())
        dest.chmod(0o644)
    shim = icu / "libandroidicu/libandroidicu" / apex / "libandroidicu.so"
    dest = directory / shim.name
    if shim.exists():
        dependencies(shim)
        dest.write_bytes(shim.read_bytes())
    else:
        # The static implementation can precede the final shared APEX build.
        archive = (icu / "libandroidicu/static_shim/libandroidicu_static" /
                   (arch + "_static_apex10000_sabi") / "libandroidicu_static.a")
        version = aosp / "external/icu/libandroidicu/libandroidicu.map.txt"
        subprocess.run([aosp / "prebuilts/clang/host/linux-x86/clang-r584948/bin/clang++",
                        "--target=armv7a-linux-androideabi37", "-nostdlib", "-shared", "-fuse-ld=lld",
                        "-Wl,--soname,libandroidicu.so", f"-Wl,--version-script={version}",
                        "-Wl,--no-undefined", "-Wl,--whole-archive", archive, "-Wl,--no-whole-archive",
                        directory / "libicui18n.so", directory / "libicuuc.so",
                        *(system / "lib" / (name + ".so") for name in ("libbase", "liblog", "libc++")),
                        *(system / "lib/bootstrap" / (name + ".so") for name in ("libc", "libm", "libdl")),
                        "-o", dest], check=True)
        dependencies(dest)
    dest.chmod(0o644)
    config = system / "etc/ld.config.txt"
    (system / "bin/sqlite").mkdir()
    (system / "bin/sqlite").chmod(0o755)
    paths = "/system/lib/sqlite:/system/lib"
    if (system / "bin/linker").is_symlink():
        paths = "/apex/com.android.runtime/lib/bionic:" + paths
    config.write_text("dir.sqlite = /system/bin/sqlite\n" + config.read_text() +
                      f"\n[sqlite]\nnamespace.default.isolated = true\nnamespace.default.search.paths = {paths}\n")
    compile_probe(system, aosp, "sqlite/lock-test", "sqlite_probe.c",
                  ["-I", aosp / "external/sqlite/dist/sqlite-default", directory / "libsqlite.so"])
    rc = system / "etc/init/hw/init.rc"
    rc.write_text(rc.read_text() + """
on early-boot
    exec u:r:shell:s0 shell shell -- /system/bin/sqlite/lock-test
""")


def verify_shell_probe(log, name):
    service = rb"exec [0-9]+ \(/system/bin/" + re.escape(name.encode()) + rb"\)"
    start = re.search(rb"SVC_EXEC service '(" + service + rb")' pid ([0-9]+) "
                      rb"\(uid 2000 gid 2000[+]0 context u:r:shell:s0\)", log)
    if not start or (b"Service '" + start[1] + b"' (pid " + start[2] +
                     b") exited with status 0 ") not in log[start.end():]:
        raise ValueError(f"Shell probe failed: {name}")


def verify_sqlite(log):
    verify_shell_probe(log, "sqlite/lock-test")


def enable_fuse(root, aosp, quota):
    build_fuse(root / "system", aosp)
    for path in (root / "storage", root / "storage/emulated"):
        path.mkdir()
        path.chmod(0o755)
    rc = root / "system/etc/init/hw/init.rc"
    rc.write_text(rc.read_text() + """
service mid4x10-fuse /system/bin/mid4x10-fuse-server
    user root
    group root media_rw
    timeout_period 15
    disabled
    oneshot

on post-fs-data
    mkdir /data/media 0770 media_rw media_rw encryption=None
    mkdir /mnt/user 0750 root media_rw
    mkdir /mnt/user/0 0750 root media_rw
    mkdir /mnt/user/0/emulated 0700 root root
    start mid4x10-fuse
    exec u:r:shell:s0 shell shell -- /system/bin/mid4x10-fuse-client
    wait_for_prop init.svc.mid4x10-fuse stopped
""")
    if quota:
        compile_probe(root / "system", aosp, "mid4x10-quota-test", "quota_probe.c",
                      ["-I", aosp / "external/selinux/libselinux/include", root / "system/lib/libselinux.so"])
        rc.write_text(rc.read_text() + "    exec -- /system/bin/mid4x10-quota-test\n")


def verify_fuse(log, quota=False):
    if quota and not re.search(rb"Service 'exec [0-9]+ \(/system/bin/mid4x10-quota-test\)' "
                               rb"\(pid [0-9]+\) exited with status 0 ", log):
        raise ValueError("Missing installd quota results")
    if not re.search(rb"mid4x10-fuse-client\)' pid [0-9]+ \(uid 2000 gid 2000\+0 context u:r:shell:s0\)", log):
        raise ValueError("FUSE client did not run as shell")
    for name in (rb"mid4x10-fuse", rb"exec [0-9]+ \(/system/bin/mid4x10-fuse-client\)"):
        if not re.search(rb"Service '" + name + rb"' \(pid [0-9]+\) exited with status 0 ", log):
            raise ValueError("FUSE server or client did not exit cleanly")


def enable_usb(root, aosp):
    compile_probe(root / "system", aosp, "mid4x10-usb-test", "usb_mounts.c")
    name = "mid4x10-usb.rc"
    destination = root / "system/etc/init" / name
    destination.write_bytes((sd_card.BOARD / name).read_bytes())
    destination.chmod(0o644)
    rc = root / "system/etc/init/hw/init.rc"
    rc.write_text(rc.read_text() + """
on late-fs
    exec -- /system/bin/mid4x10-usb-test
    write /dev/kmsg MID4X10-usb-configfs=${sys.usb.configfs}
""")


def verify_usb(log):
    test = re.search(rb"Service 'exec [0-9]+ \(/system/bin/mid4x10-usb-test\)' "
                     rb"\(pid [0-9]+\) exited with status 0 ", log)
    if not test or log.find(b"MID4X10-usb-configfs=2") < test.end():
        raise ValueError("Missing USB FunctionFS endpoints or board configfs mode")
    for line in log.splitlines():
        if b"mid4x10-usb.rc" in line and (b"failed" in line or b"error" in line.lower()):
            raise ValueError(f"Android USB init error: {line!r}")


def enable_manager(root, product, aosp, services, keystore=False, apexd=False, vold=False):
    system = root / "system"
    for path, mode, data in second_stage.binaries(product, services=services, keystore=keystore, apexd=apexd, vold=vold):
        dest = root / path
        if dest.exists() and dest.read_bytes() != data:
            raise ValueError(f"Inconsistent platform dependency: {path}")
        dest.write_bytes(data)
        dest.chmod(stat.S_IMODE(mode))
    for path in ("etc/init/servicemanager.rc", "etc/selinux/plat_service_contexts"):
        data = (services / "system" / path).read_bytes()
        (system / path).write_bytes(data)
        (system / path).chmod(0o644)
    ndk = aosp / "frameworks/native/libs/binder/ndk"
    compile_probe(system, aosp, "mid4x10-manager-test", "manager_probe.c",
                  ["-I", ndk / "include_platform", "-I", ndk / "include_ndk",
                   system / "lib/libbinder_ndk.so"])
    rc = system / "etc/init/hw/init.rc"
    rc.write_text("""on init
    mkdir /dev/cpuset/foreground
    copy /dev/cpuset/cpus /dev/cpuset/foreground/cpus
    copy /dev/cpuset/mems /dev/cpuset/foreground/mems
    mkdir /dev/binderfs
    mount binder binder /dev/binderfs stats=global
    chmod 0755 /dev/binderfs
    symlink /dev/binderfs/binder /dev/binder
    symlink /dev/binderfs/hwbinder /dev/hwbinder
    symlink /dev/binderfs/vndbinder /dev/vndbinder
    chmod 0666 /dev/binderfs/binder
    chmod 0666 /dev/binderfs/hwbinder
    chmod 0666 /dev/binderfs/vndbinder

""" + rc.read_text() + """
on early-boot
    start servicemanager
    wait_for_prop servicemanager.ready true
    write /dev/kmsg MID4X10-manager-ready=${servicemanager.ready}
    exec - shell shell -- /system/bin/mid4x10-manager-test
""")


def verify_manager(log):
    if b"Failed to apply ProcessCapacityHigh" in log or b"Could not self register servicemanager" in log:
        raise ValueError("Android servicemanager configuration failed")
    start = log.find(b"Starting sm instance on /dev/binder")
    ready = log.find(b"MID4X10-manager-ready=true")
    client = re.search(rb"Service 'exec [0-9]+ \(/system/bin/mid4x10-manager-test\)' "
                       rb"\(pid [0-9]+\) exited with status 0 ", log)
    if not client or not 0 <= start < ready < client.start() < log.find(b"Received sys.powerctl='reboot'"):
        raise ValueError("Missing Android servicemanager startup or remote Binder response")


SENSOR_SERVICE = "android.hardware.sensors-service.mid4x10"
CAMERA_SERVICE = "android.hardware.camera.provider-V4-service"


def install_discovery_manifest(root, product):
    system = root / "system"
    vendor = root / "vendor"
    for directory in ("bin/hw", "etc/init", "etc/vintf/manifest"):
        (vendor / directory).mkdir(parents=True, exist_ok=True)
    (system / "etc/vintf").mkdir()
    # Use the same board root and policy level as Soong. A bootstrap tree
    # without host tools can still exercise libvintf on the source XML.
    manifest = vendor / "etc/vintf/manifest.xml"
    assembler = product.resolve().parents[2] / "host/linux-x86/bin/assemble_vintf"
    if assembler.is_file():
        subprocess.run([assembler, "-i", "manifest.xml", "-o", manifest.resolve()],
                       cwd=sd_card.BOARD, env=dict(os.environ, BOARD_SEPOLICY_VERS="202604"), check=True)
        print("Assembled the Polaroid device manifest with AOSP assemble_vintf")
    else:
        manifest.write_bytes((sd_card.BOARD / "manifest.xml").read_bytes())
    (system / "etc/vintf/manifest.xml").write_text('<manifest version="1.0" type="framework" />')
    for directory in (vendor / "bin", vendor / "bin/hw", vendor / "etc/init", vendor / "etc/vintf",
                      vendor / "etc/vintf/manifest", system / "etc/vintf"):
        directory.chmod(0o755)
        for file in directory.iterdir():
            if file.is_file():
                file.chmod(0o644)


def install_discovery_hal(root, binaries, config, name, server, client):
    system = root / "system"
    vendor = root / "vendor"
    for filename, directory in ((name + ".xml", "etc/vintf/manifest"), (name + ".rc", "etc/init")):
        (vendor / directory / filename).write_bytes((config / filename).read_bytes())
        (vendor / directory / filename).chmod(0o644)
    for filename, dest in ((server, vendor / "bin/hw"), (client, system / "bin")):
        (dest / filename).write_bytes((binaries / filename).read_bytes())
        (dest / filename).chmod(0o755)


def enable_sensor_hal(root, product, sensors, stream):
    system = root / "system"
    vendor = root / "vendor"
    install_discovery_hal(root, sensors, sd_card.BOARD / "sensors", "sensors",
                          SENSOR_SERVICE, "mid4x10-sensor-discovery")
    if stream:
        # Earlier discovery clients ignored argv and would silently pass.
        if b"--stream\0" not in (sensors / "mid4x10-sensor-discovery").read_bytes():
            raise ValueError("Rebuild the sensor client with streaming support")
        rules = (sd_card.BOARD / "ueventd.rc").read_text()
        (vendor / "etc/ueventd.rc").write_text(rules.replace(
            "/devices/platform/2005a000.i2c/i2c-2/2-003d/", "/devices/i2c-0/0-003d/"))
        (vendor / "etc/ueventd.rc").chmod(0o644)
    for name in ("android.hardware.common-V2-ndk", "android.hardware.common.fmq-V1-ndk",
                 "android.hardware.sensors-V3-ndk", "libfmq"):
        lib = name + ".so"
        src = product / "system/lib" / lib
        if not src.exists() and name == "android.hardware.sensors-V3-ndk":
            obj = product.resolve().parents[2] / "soong/.intermediates/hardware/interfaces/sensors/aidl"
            src = obj / name / "android_arm_armv7-a-neon_cortex-a7_shared" / lib
        (system / "lib" / lib).write_bytes(src.read_bytes())
        (system / "lib" / lib).chmod(0o644)
    rc = system / "etc/init/hw/init.rc"
    rc.write_text(rc.read_text() + """
on early-boot
    start vendor.sensors-mid4x10
    exec - shell shell -- /system/bin/mid4x10-sensor-discovery""" + (" --stream" if stream else "") + "\n")


def verify_sensor_hal(log, stream=False):
    suffix = b" --stream" if stream else b""
    start = log.find(b"starting service 'vendor.sensors-mid4x10'")
    client = re.search(rb"Service 'exec [0-9]+ \(/system/bin/mid4x10-sensor-discovery" + suffix + rb"\)' "
                       rb"\(pid [0-9]+\) exited with status 0 ", log)
    declared = log.find(b"uid=1000,sid=u:r:hal_sensors_default:s0) Found "
                        b"android.hardware.sensors.ISensors/default in device VINTF manifest")
    if stream:
        loaded = log.find(b"Loaded kernel module /lib/modules/mid4x10_input_test.ko")
        lookup = log.find(b"uid=2000,sid=u:r:mid4x10_sensor_client:s0) Found "
                          b"android.hardware.sensors.ISensors/default in device VINTF manifest")
        if not client or not 0 <= loaded < start < lookup < client.start():
            raise ValueError("Missing virtual input module or successful FMQ client exit")
    if not client or not 0 <= start < declared < client.start() < log.find(b"Received sys.powerctl='reboot'"):
        raise ValueError("Missing remote Android Sensors V3 accelerometer discovery")


def camera_mode(cif, capture):
    if capture and not cif:
        raise ValueError("Camera capture needs virtual CIF")
    return " --capture" if capture else " --cif" if cif else ""


def enable_camera_hal(root, product, camera, cif=False, capture=None):
    if __package__:
        from .mesa_files import system_libraries
    else:
        from mesa_files import system_libraries
    client = "mid4x10-camera-discovery"
    install_discovery_hal(root, camera, camera, "camera", CAMERA_SERVICE, client)
    # The linker supplies ld-android.so. Leave the existing manager and
    # bootstrap libraries in place when resolving both executable closures.
    system = root / "system"
    seen = {lib.name for lib in (system / "lib").glob("*.so")} | {"ld-android.so"}
    pending = []
    mode = camera_mode(cif, capture)
    identity = "shell shell"
    binaries = [camera / CAMERA_SERVICE, camera / client]
    if cif:
        if mode.strip().encode() + b"\0" not in binaries[1].read_bytes():
            raise ValueError("Camera client lacks requested CIF mode")
        identity = "cameraserver cameraserver camera"
        rules = root / "vendor/etc/ueventd.rc"
        with rules.open("a") as out:
            out.write("\n/dev/video0 0660 cameraserver camera\n")
            if capture:
                out.write("/dev/dri/renderD128 0660 cameraserver graphics\n")
        rules.chmod(0o644)
    if capture:
        if b"QEMU VKMS render client" not in (capture / "gralloc.minigbm.so").read_bytes():
            raise ValueError("Camera capture needs gralloc built with --camera-render")
        hw = system / "lib/hw"
        hw.mkdir(exist_ok=True)
        hw.chmod(0o755)
        probe = "libmid4x10_minigbm_probe.so"
        for name, dest in (("gralloc.minigbm.so", hw / "gralloc.default.so"), (probe, system / "lib" / probe)):
            binaries.append(capture / name)
            dest.write_bytes(binaries[-1].read_bytes())
            dest.chmod(0o644)
        seen.add(probe)
    for binary in binaries:
        dynamic = subprocess.check_output(["readelf", "-dW", binary], text=True,
                                          env=dict(os.environ, LC_ALL="C"))
        for lib in re.findall(r"NEEDED.*?\[(.*?)\]", dynamic):
            if not re.fullmatch(r"[a-zA-Z0-9._@+-]+\.so", lib):
                raise ValueError(f"Unexpected camera dependency {lib!r}")
            pending.append(lib)
    for path, _, data in system_libraries(product, pending, seen):
        (root / path).write_bytes(data)
        (root / path).chmod(0o644)
    rc = system / "etc/init/hw/init.rc"
    rc.write_text(rc.read_text() + f"""
on early-boot
    start vendor.camera-mid4x10
    exec - {identity} -- /system/bin/mid4x10-camera-discovery{mode}
""")


def verify_camera_hal(log, *, cif=False, capture=False):
    mode = camera_mode(cif, capture).encode()
    start = log.find(b"starting service 'vendor.camera-mid4x10'")
    if cif:
        graph = log.find(b"GC0329 CIF graph verified")
        queue = log.find(b"GC0329 CIF vb2 queue verified")
        if not 0 <= graph < queue < start or b"policy capability memfd_class=1" not in log[:start]:
            raise ValueError("Missing virtual CIF graph, queue or SELinux memfd_class")
        if re.search(rb"avc: +denied.*scontext=u:r:(?:hal_camera_default|cameraserver):", log):
            raise ValueError("Camera SELinux denial")
    instance = b"android.hardware.camera.provider.ICameraProvider/internal/0 in device VINTF manifest"
    declared = log.find(b"uid=1047,sid=u:r:hal_camera_default:s0) Found " + instance)
    client = re.search(rb"Service 'exec [0-9]+ \(/system/bin/mid4x10-camera-discovery" + mode + rb"\)' "
                       rb"\(pid ([0-9]+)\) exited with status 0 ", log)
    if not client or not 0 <= start < declared < client.start() < log.find(b"Received sys.powerctl='reboot'"):
        raise ValueError("Missing camera provider declaration or remote discovery client success")
    identity = b"1047,sid=u:r:cameraserver" if cif else b"2000,sid=u:r:dumpstate"
    lookup = b"Caller(pid=" + client[1] + b",uid=" + identity + b":s0) Found " + instance
    if lookup not in log[start:client.start()]:
        raise ValueError("Missing declared camera instance lookup by the discovery client")


def vendor_reload(root, modules, touch):
    # Reproduce TARGET_COPY_OUT_VENDOR=system/vendor and the root symlink.
    vendor = root / "system/vendor"
    (root / "vendor").rename(vendor)
    (root / "vendor").symlink_to("system/vendor")
    pending = {"lib/firmware/rtlwifi/rtl8723bs_nic.bin", "lib/firmware/rtl_bt/rtl8723bs_fw.bin",
               "lib/firmware/rtl_bt/rtl8723bs_config.bin"}
    if touch:
        pending.add("lib/firmware/silead/midb147pce51.fw")
    for path, mode, data in modules:
        if mode != 0o100400 or path not in pending:
            continue
        pending.remove(path)
        dest = vendor / path.removeprefix("lib/")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.parent.parent.chmod(0o755)
        dest.parent.chmod(0o755)
        dest.write_bytes(data)
        dest.chmod(0o644)
    if pending:
        raise ValueError(f"Missing firmware inputs: {sorted(pending)}")
    rc = vendor / "etc/init/mid4x10-reload.rc"
    rc.parent.mkdir(exist_ok=True)
    rc.parent.chmod(0o755)
    rc.write_text("on late-fs\n    write /sys/module/mid4x10_radio_test/parameters/reload "
                  + ("1" if touch else "0") + "\n")
    rc.chmod(0o644)


def verify_reload(log, touch):
    cold = log.find(b"MID4X10-coldboot-ready=true")
    action = log.find(b"processing action (late-fs) from (/vendor/etc/init/mid4x10-reload.rc:")
    passed = log.find(b"MID4X10: vendor firmware readback passed (%d files)" % (4 if touch else 3))
    if not 0 <= cold < action < passed < log.find(b"Received sys.powerctl='reboot'"):
        raise ValueError("Missing vendor firmware readback after coldboot")


def make_disk(tmp, product, policy, aosp, *, zram=False, sd=False, usb=False, services=None, sensors=None,
              stream=False, touch=False, reload_modules=None, fuse=False, quota=False, art=None, apex_mounts=False,
              sqlite=None, accounting=False, tee_client=None, keystore=False, entropy=False, agreement_probe=False,
              module_hash=False, vold=False, protector=False, wifi_mac=False, camera=None,
              camera_cif=False, camera_capture=None):
    if (camera_cif or camera_capture) and not camera:
        raise ValueError("Virtual CIF needs camera HAL")
    if camera and (not services or not sd or tee_client):
        raise ValueError("The camera test requires a separate SD and servicemanager guest")
    root = tmp / "root"
    root.mkdir()
    populate(root, product, policy, aosp, zram=zram, sd=sd)
    if fuse:
        if not sd or not zram:
            raise ValueError("FUSE test requires the SD data and zram runtime")
        enable_fuse(root, aosp, quota)
    if usb or sensors or camera:
        # The platform init mounts configfs before the board actions.
        (root / "config").mkdir()
        (root / "config").chmod(0o755)
        rc = root / "system/etc/init/hw/init.rc"
        rc.write_text("on init\n    mount configfs none /config nodev noexec nosuid\n\n" + rc.read_text())
    if usb:
        if not sd or not zram:
            raise ValueError("USB init test requires the SD late-fs trigger and zram runtime")
        enable_usb(root, aosp)
    if services:
        if not zram:
            raise ValueError("The manager test requires the zram test runtime")
        enable_manager(root, product, aosp, services, keystore, module_hash, vold)
    if tee_client:
        if not services or not sd or sensors:
            raise ValueError("KeyMint test requires its own SD and servicemanager guest")
        from tee_registry import install
        install(root, aosp, tee_client, compile_probe, entropy=entropy, agreement_probe=agreement_probe,
                vold=vold, protector=protector, wifi_mac=wifi_mac)
        if keystore:
            from tee_registry import install_keystore
            install_keystore(root, aosp, services, compile_probe)
            if module_hash:
                from tee_registry import install_apex
                install_apex(root, services, aosp, compile_probe, vold=vold)
                (root / "system/etc/fstab.mid4x10").write_bytes(sd_card.PRODUCT_FSTAB)
    if sensors or camera:
        if not services or not sd:
            raise ValueError("The Sensors test requires SD and servicemanager")
        install_discovery_manifest(root, product)
    if sensors:
        enable_sensor_hal(root, product, sensors, stream)
    if camera:
        enable_camera_hal(root, product, camera, camera_cif, camera_capture)
    if touch:
        if not sd or not zram:
            raise ValueError("Touch test requires the SD late-fs trigger and zram runtime")
        compile_probe(root / "system", aosp, "mid4x10-touch-test", "touch_stream.c")
        rc = root / "system/etc/init/hw/init.rc"
        rc.write_text(rc.read_text() + """
on late-fs
    exec u:r:shell:s0 shell shell input -- /system/bin/mid4x10-touch-test
""")
    if reload_modules:
        vendor_reload(root, reload_modules, touch)
    if art:
        from ram.art_smoke import enable_sd
        enable_sd(root, aosp, *art, mounted=apex_mounts)
    if accounting:
        enable_accounting(root / "system", aosp)
    if sqlite:
        enable_sqlite(root / "system", aosp, sqlite)
    disk = tmp / "system.raw"
    subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-L", "system", "-d", root,
                    "-E", "root_owner=0:0", disk, "160M" if art or module_hash else "64M"], check=True)
    names = ["/"] + sorted("/" + str(p.relative_to(root)) for p in root.rglob("*"))
    labels = subprocess.run(["matchpathcon", "-N", "-n", "-f", policy / "plat_file_contexts",
                             *names], text=True, capture_output=True, check=True).stdout.splitlines()
    commands = []
    for path, label in zip(names, labels, strict=True):
        if not re.fullmatch(r"/[a-zA-Z0-9._@+/\-]*", path) or not re.fullmatch(
                r"u:object_r:[a-zA-Z0-9_]+:s0", label):
            raise ValueError(f"Invalid image entry {path} {label}")
        if (art and path == "/system/bin/dalvikvm32") or (sqlite and path == "/system/bin/sqlite/lock-test"):
            label = "u:object_r:shell_exec:s0"
        if accounting and path == "/system/bin/mid4x10-accounting":
            label = "u:object_r:shell_exec:s0"
        # Run the test-only probes in the existing toolbox domain.
        if zram and path in ("/system/bin/mid4x10-swap-test", "/system/bin/mid4x10-usb-test"):
            label = "u:object_r:toolbox_exec:s0"
        if fuse and path == "/system/bin/mid4x10-fuse-server":
            label = "u:object_r:vold_exec:s0"
        if quota and path == "/system/bin/mid4x10-quota-test":
            label = "u:object_r:installd_exec:s0"
        if fuse and path == "/system/bin/mid4x10-fuse-client":
            label = "u:object_r:shell_exec:s0"
        if touch and path == "/system/bin/mid4x10-touch-test":
            label = "u:object_r:shell_exec:s0"
        if services and path in ("/system/bin/mid4x10-manager-test", "/system/bin/mid4x10-keystore-test",
                                 "/system/bin/mid4x10-sensor-discovery", "/system/bin/mid4x10-camera-discovery"):
            # Use an existing diagnostic domain with service_manager find.
            label = "u:object_r:dumpstate_exec:s0"
        if camera_cif and path == "/system/bin/mid4x10-camera-discovery":
            label = "u:object_r:cameraserver_exec:s0"
        if stream and path == "/system/bin/mid4x10-sensor-discovery":
            label = "u:object_r:mid4x10_sensor_client_exec:s0"
        vendor_path = path.removeprefix("/system")
        expected = None
        if tee_client and path in ("/system/bin/mid4x10-keymint-client", "/system/bin/mid4x10-entropy",
                                   "/system/bin/mid4x10-protector", "/system/bin/mid4x10-agreement",
                                   "/system/bin/mid4x10-wifi-mac", "/system/bin/mid4x10-modules"):
            label = "u:object_r:keystore_exec:s0"
        if tee_client and path == "/vendor/bin/hw/android.hardware.security.keymint-service":
            expected = "u:object_r:hal_keymint_default_exec:s0"
        if camera and vendor_path == "/vendor/bin/hw/" + CAMERA_SERVICE:
            expected = "u:object_r:hal_camera_default_exec:s0"
        if sensors and vendor_path == "/vendor/bin/hw/" + SENSOR_SERVICE:
            expected = "u:object_r:hal_sensors_default_exec:s0"
        if reload_modules and vendor_path.startswith("/vendor/firmware/") and (root / path[1:]).is_file():
            expected = "u:object_r:vendor_mid4x10_firmware:s0"
        if expected:
            label = subprocess.check_output(["matchpathcon", "-N", "-n", "-f",
                                             root / "vendor/etc/selinux/vendor_file_contexts", path],
                                            text=True).strip()
            if label != expected:
                raise ValueError(f"Missing Polaroid label {expected} for {path}")
        commands.extend([f"set_inode_field {path} uid 0", f"set_inode_field {path} gid 0",
                         f"ea_set {path} security.selinux {label}"])
    result = subprocess.run(["debugfs", "-w", "-f", "-", disk],
                            input="\n".join(commands) + "\n", text=True, capture_output=True, check=True)
    if result.stderr.splitlines()[1:]:
        raise ValueError(result.stderr)
    subprocess.run(["e2fsck", "-fn", disk], check=True, stdout=subprocess.PIPE,
                   stderr=subprocess.STDOUT)
    return disk


def verify_zram(log):
    before = log.find(b"] MID4X10-coldboot-ready=true\n")
    after = log.find(b"Received sys.powerctl='reboot'")
    action = log.find(b"processing action (post-fs) from (/system/etc/init/mid4x10-zram.rc:")
    swaps = re.findall(rb"Adding [^\n]+ swap on [^\n]+", log)
    if (len(swaps) != 1 or not re.match(
            rb"Adding 524284k swap on /dev/block/zram0\.\s+Priority:100 ", swaps[0])
            or not 0 <= before < action < log.find(swaps[0]) < after):
        raise ValueError(f"Expected only a 512 MiB zram0 swap device after coldboot: {swaps!r}")

    test = re.search(rb"Service 'exec [0-9]+ \(/system/bin/mid4x10-swap-test\)' "
                     rb"\(pid [0-9]+\) exited with status 0 ", log)
    if not test or not log.find(swaps[0]) < test.start() < after:
        raise ValueError("Page-out and data verification did not complete successfully")


def verify(log, *, sd=False, online=4):
    device = b"/dev/block/by-name/system" if sd else b"/dev/block/vda"
    mount = b"__mount(source=" + device + b",target=/system,type=ext4)=0: Success"
    if sd and (b"mmcblk0: p1 p2 p3" not in log or b"/dev/block/vda" in log
               or not 0 <= log.find(b"found via partition UUID") < log.find(mount)
               or not re.search(rb"EXT4-fs \(mmcblk0p2\): mounted filesystem [^ ]+ ro ", log)):
        raise ValueError("Missing GPT SD partitions or unexpected virtio fallback")
    if sd:
        mounted = log.find(b"__mount(source=/dev/block/by-name/mid4x10-data,target=/data,type=ext4)=0: Success")
        if not (0 <= log.find(b"MID4X10-coldboot-ready=true") < mounted <
                log.find(b"processing action (post-fs-data)") <
                log.find(b"Umounted /dev/block/mmcblk0p3:/data opts rw,seclabel,nosuid,nodev,noatime")):
            raise ValueError("Missing late SD data mount or clean unmount")
    if mount not in log or log.find(mount) >= log.find(b"Switching root to '/system'"):
        raise ValueError(f"No successful system mount before switch_root: {log[-1500:]!r}")
    if not re.search(rb"smp: Brought up 1 node, " + str(online).encode() + rb" CPUs?\b", log):
        raise ValueError(f"Expected {online} guest CPUs online")
    if re.search(rb"[Cc]ontroller [a-z]+ is not found|Failed to read task profiles", log):
        raise ValueError("Incomplete Android process group configuration")
    second_stage.verify(log, system_disk=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("product", type=Path)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("policy", type=Path)
    parser.add_argument("--zram", action="store_true", help="exercise the board swap configuration")
    parser.add_argument("--sd", action="store_true", help="use a GPT card on virtual SDHCI")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        disk = make_disk(Path(tmp), args.product, args.policy, args.aosp, zram=args.zram, sd=args.sd)
        payload = first_stage((args.product / "ramdisk/init").read_bytes(), sd=args.sd)
        hardware = "mid4x10" if args.sd else "virt"
        cmdline = f"rdinit=/init androidboot.hardware={hardware} printk.devkmsg=on loglevel=8 panic=1"
        if args.sd:
            disk, uuid = sd_card.make_card(tmp, disk)
            cmdline += " androidboot.boot_part_uuid="
            wrong = run_guest(args.kernel, payload, 1024, cmdline + str(uuid4()),
                              system_disk=disk, cpus=4, sd=True)
            if (b"mmcblk0: p1 p2 p3" not in wrong or
                    b"boot partition not found after polling timeout" not in wrong or
                    b"Switching root" in wrong or b"target=/system" in wrong):
                raise ValueError("Wrong boot UUID must stop init before mounting system")
            print("Android rejected an unrelated boot UUID before mounting system")
            cmdline += uuid
        log = run_guest(args.kernel, payload, 1024, cmdline, system_disk=disk, cpus=4, sd=args.sd,
                        inspect_card=sd_card.verify_writes if args.sd else None)
        if args.sd:
            print("Verified persistent data, clean ext4 and unchanged boot and system partitions")
        verify(log, sd=args.sd)
        if args.zram:
            verify_zram(log)
            print("Android activated zram0 with 524284 KiB usable swap at priority 100")
            print("8 MiB data verified after page-out and swap-in")
        backend = "GPT microSD" if args.sd else "virtio"
        print(f"Android mounted the {backend} system disk, switched root and completed coldboot")
