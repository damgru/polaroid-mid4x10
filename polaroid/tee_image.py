#!/usr/bin/env python3
"""Exercise the full Android product on a disposable secure ARM virt SD snapshot."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

from check_stock import read_local, require
from prepare_vm_copy import prepare, shared
from ram import sd_card, secure_guest, system_disk, tee_registry
from ram.loop_watch import RCU_STALL


RC = f"""service vendor.mid4x10-keymint /vendor/bin/hw/{tee_registry.SERVER}
    class early_hal
    user nobody
    group keystore
    interface aidl android.hardware.security.keymint.IKeyMintDevice/default
    interface aidl android.hardware.security.sharedsecret.ISharedSecret/default
"""


def lvds_libraries(package):
    """Use a private Softpipe build with the tablet's unmodified HWC."""
    from ram.mesa_files import dependencies

    for name, marker in (("egl/libEGL_mid4x10.so", b"rockchip"), ("libgallium_dri.so", b"softpipe")):
        path = package / name
        dependencies(path)
        data = read_local(path, 64 << 20)
        require(marker in data and (name != "egl/libEGL_mid4x10.so" or b"vkms" not in data),
                "expected VM Rockchip Softpipe library " + name)
        yield "lib/" + name, data


def vkms_libraries(image):
    from audit_image import Ext4

    require(image.is_file(), "expected a local raw VM image")
    fs = Ext4(image)
    for name, marker in (("egl/libEGL_mid4x10.so", b"vkms"),
                         ("hw/mapper.minigbm.so", b""),
                         ("libgallium_dri.so", b"softpipe"),
                         ("libminigbm_gralloc.so", b"backend_vkms")):
        path = "/system/vendor/lib/" + name
        require(fs.regular(path) <= 64 << 20, "oversize driver")
        data = fs.read("cat", path)
        require(data.startswith(b"\x7fELF\x01\x01") and data[16:20] == b"\x03\x00\x28\x00"
                and marker in data, "expected VM ARM shared library " + name)
        yield "lib/" + name, data


# One verified Android 17 r1 VM build with the taskbar lifecycle fix.
# Keep the signed package and its ARM ART artifacts together.
LAUNCHER = {
    "Launcher3QuickStep.apk": "84ab0c14214f0e85289b39ef2426ad598abf4b8cd97bf8a78ac892b1f53a4412",
    "oat/arm/Launcher3QuickStep.odex": "b537b952965002ea6fb23e6a42ad968b7b90b15a5cba7a7a4c0378b1effc0fc7",
    "oat/arm/Launcher3QuickStep.vdex": "9249751a8158c8919320bdba1be9b5d04d5d5b274d9444d1c5fdb2332167fda6",
}


# Same signed APK and VDEX after rebuilding the priority experiment boot classpath.
PRIORITY_LAUNCHER = {
    **LAUNCHER,
    "oat/arm/Launcher3QuickStep.odex": "cb644747ea04c9527e816c45b39a34bab06d4542275d4cf421ca2f4afb4e0c8f",
}


def launcher_files(fs, *, priority=False):
    expected = PRIORITY_LAUNCHER if priority else LAUNCHER
    for name, digest in expected.items():
        path = "system_ext/priv-app/Launcher3QuickStep/" + name
        source = "/system/" + path
        require(0 < fs.regular(source) <= 32 << 20, "invalid launcher artifact size")
        data = fs.read("cat", source)
        require(hashlib.sha256(data).hexdigest() == digest, "unexpected VM launcher artifact " + name)
        yield path, data


def rebuild_launcher_art(tmp, product, files, *, speed=False):
    """Compile the pinned APK against the tablet boot images, keeping its signature intact."""
    from android import build_apex_preopt as pre

    system = product / "system"
    prefix = "system_ext/priv-app/Launcher3QuickStep/"
    apk = prefix + "Launcher3QuickStep.apk"
    location = "/system/" + apk
    ref = (system / prefix / "oat/arm/Launcher3QuickStep.odex").read_bytes()
    libs = [system / pre.jar_path(name) for name in pre.WINDOW]
    work = tmp / "launcher-art"
    work.mkdir()
    dest = work / "Launcher3QuickStep.odex"
    with pre.memory_file(files[apk]) as (source, fds):
        compiler = "speed" if speed else "verify"
        cmd = [*pre.flags(product.parents[2], system, ref, compiler=compiler),
               "--dex-file=" + source, "--dex-location=" + location,
               "--oat-file=" + str(dest), "--class-loader-context=" + pre.context(libs),
               "--stored-class-loader-context=" + pre.context(["/system" + name for name in pre.WINDOW])]
        subprocess.run(cmd, pass_fds=fds, cwd=work, timeout=300, check=True, capture_output=True,
                       env={**os.environ, "TMPDIR": str(work), "ANDROID_DATA": str(work)})
    odex, vdex = dest.read_bytes(), dest.with_suffix(".vdex").read_bytes()
    pre.verify_art(ref, odex, vdex, location, pre.tag(ref, "classpath"), compiler)
    files[prefix + "oat/arm/Launcher3QuickStep.odex"] = odex
    files[prefix + "oat/arm/Launcher3QuickStep.vdex"] = vdex


AUDIO_PATH = "apex/com.android.hardware.audio.apex"
AUDIO_HASHES = {
    "base": "f01014d4c65f7675d975a008cddbe7186278b69e977d27e34a997f5779877297",
    "routed": "1c51261f4fd8af1ffd7f0292965c2f0b8c48f6ea5af0dd7bef948f0b7b8db091",
    "duplex": "06f7f04e37e494d79e2d998091327cce28dfff47423a0d4f88345e23032271dd",
}


def audio_package(fs, candidate):
    original = fs.contents("/system/vendor/" + AUDIO_PATH, limit=64 << 20)
    require(hashlib.sha256(original).hexdigest() == AUDIO_HASHES["base"], "unexpected base audio APEX")
    data = read_local(candidate, 64 << 20)
    require(hashlib.sha256(data).hexdigest() in (AUDIO_HASHES["routed"], AUDIO_HASHES["duplex"]),
            "unexpected routed audio APEX")
    return data


# Free-space targets from AOSP tablet-7in-hdpi-1024-dalvik-heap.mk.
# Keep the Go heap limits and initial size identical in both runs.
HEAP_TARGETS = {
    b"dalvik.vm.heapminfree": b"512k",
    b"dalvik.vm.heapmaxfree": b"8m",
    b"dalvik.vm.heaptargetutilization": b"0.75",
}


def compact_heap(props):
    lines = [line.strip() for line in props.splitlines() if not line.lstrip().startswith(b"#")]
    for key, value in ((b"dalvik.vm.heapgrowthlimit", b"128m"), (b"dalvik.vm.heapsize", b"256m")):
        require([line for line in lines if line.partition(b"=")[0].strip() == key] == [key + b"=" + value],
                "unexpected Go heap limits")
    require(not any(line.partition(b"=")[0].strip() in HEAP_TARGETS for line in lines),
            "existing heap target")
    return props + b"\n" + b"".join(k + b"=" + v + b"\n" for k, v in HEAP_TARGETS.items())


def single_broadcast_queue(props):
    key = b"activity_manager_native_boot.bcast_max_running_process_queues"
    require(key not in props, "existing broadcast queue setting")
    return props + b"\npersist.sys." + key + b"=1\n"


def usb_guest_policy(policy):
    board = b"/devices/platform/10180000.usb/udc/10180000.usb/state"
    guest = b"/devices/platform/dummy_udc.0/udc/dummy_udc.0/state"
    label = b'(genfscon sysfs "' + board + b'" (u object_r sysfs_udc ((s0) (s0))))'
    require(policy.splitlines().count(label) == 1 and b"dummy_udc" not in policy,
            "expected one tablet UDC label and no virtual controller")
    return policy + b"\n" + label.replace(board, guest) + b"\n"


def wakeup_guest_policy(policy, *, power_key=False):
    """Update an older disposable SD fixture without changing permissions."""
    prefix = b"/devices/platform/power-monitor/power_supply"
    def label(path, kind):
        return b'(genfscon sysfs "' + path + b'" (u object_r ' + kind + b' ((s0) (s0))))'

    parent = label(prefix, b"sysfs_batteryinfo")
    children = [label(prefix + b"/" + name + b"/wakeup", b"sysfs_wakeup")
                for name in (b"battery", b"usb", b"ac")]
    existing = [line for line in policy.splitlines() if prefix in line]
    if existing == [parent]:
        policy += b"\n" + b"\n".join(children) + b"\n"
    else:
        require(sorted(existing) == sorted([parent, *children]), "unexpected power supply labels")
    if power_key:
        path = b"/devices/platform/gpio-keys/wakeup"
        key = label(path, b"sysfs_wakeup")
        found = [line for line in policy.splitlines() if path in line]
        require(not found or found == [key], "unexpected power key wakeup label")
        if not found:
            policy = policy.rstrip(b"\n") + b"\n" + key + b"\n"
    return policy


def lvds_mapper_bytes(path):
    # This pinned private ARM build passed both reserved-region probes.
    require(path.name == "mapper.minigbm.so", "expected Mapper5 library")
    data = read_local(path, 8 << 20)
    require(hashlib.sha256(data).hexdigest() == "b2f7e3bd7c1b3fa6ee5dd91b733667d90540fafa80cf333a6834f5856976a003",
            "untested LVDS Mapper5 build")
    return data


FENCE_SERVICE = "bin/hw/android.hardware.composer.hwc3-service.drm"
FENCE_LABEL = "hal_graphics_composer_default_exec"
FENCE_BASE = "788f997f00a1b37081f75e8ef802977db7708d596065f666b5ef8a877003856f"
FENCE_CANDIDATE = "97f9da82ab8fb20126e606e6bd9c414ddb40dca2c1b0d539dadde1948c191aa3"


def fence_service_bytes(fs, path):
    """Only substitute the known ARM service in the matching private VM image."""
    target = "/system/vendor/" + FENCE_SERVICE
    require(hashlib.sha256(fs.contents(target)).hexdigest() == FENCE_BASE, "different VM composer base")
    require(fs.label(target) == f"u:object_r:{FENCE_LABEL}:s0".encode(), "unexpected composer label")
    require(not path.is_symlink(), "expected regular composer")
    data = read_local(path, 1 << 20)
    require(hashlib.sha256(data).hexdigest() == FENCE_CANDIDATE, "different fence candidate")
    return data


def stage(tmp, aosp, product, client, graphics=None, *, vm_runtime=False, odsign=False, vm_launcher=False,
          preopt=False, vm_audio=None, vm_compact_heap=False, vm_touch=None, h5_client=None, low_rate=False, usb=False,
          vm_single_queue=False, vm_media_speed=False, vm_wakeup=False, lvds_mesa=None, lvds_gralloc=None, lvds_mapper=None,
          fence_composer=None):
    require(not fence_composer or (vm_runtime and lvds_mesa), "fence experiment requires LVDS VM runtime")
    require(not lvds_mapper or lvds_gralloc, "LVDS mapper requires the VM allocator")
    require(not lvds_gralloc or lvds_mesa, "LVDS allocator requires the VM Mesa profile")
    require(not (graphics and lvds_mesa), "choose one VM display backend")
    require(not vm_media_speed or (vm_runtime and preopt), "media speed requires VM runtime and preopt")
    require(not vm_single_queue or vm_runtime, "single queue requires VM runtime")
    require(not vm_compact_heap or vm_runtime, "compact heap requires VM runtime")
    require(not vm_runtime or graphics or lvds_mesa, "VM runtime requires a VM display backend")
    image = product / "system.img"
    disk = tmp / "expanded.raw"
    prepare(image, disk)
    require(not disk.samefile(image) and not shared(disk), "expected independent ext4 blocks")
    if vm_audio:
        from audit_image import Ext4
        require(graphics, "VM audio requires virtual graphics")
        # Validate both pins before dex2oat and stage the exact bytes checked.
        audio = audio_package(Ext4(disk), vm_audio)
    # Removing a deduplicated Launcher3 ODEX previously freed blocks still
    # referenced by service-wifi.jar. e2fsck alone did not catch the change.
    wifi = "framework/oat/arm/apex@com.android.wifi@javalib@service-wifi.jar@classes.odex"
    original_wifi = subprocess.check_output(["debugfs", "-R", "cat /system/" + wifi, disk],
                                            stderr=subprocess.PIPE)
    reference = product / "system" / wifi
    if reference.is_file():
        require(original_wifi == reference.read_bytes(), "source Wi-Fi ODEX differs from product")
    require(client.name == "libhal_check.so" and client.is_file() and not client.is_symlink(),
            "expected a private registry-enabled libhal_check.so")
    (tmp / "bin").mkdir()
    (tmp / "lib").mkdir()
    (tmp / "lib/bootstrap").symlink_to((product / "system/lib/bootstrap").resolve())
    system_disk.compile_probe(tmp, aosp, tee_registry.SERVER, "tee_registry.c", ["-DREGISTRY_SERVER", client])
    commands = []
    expected = {}

    def add(path, data, label="vendor_configs_file", mode="644", replace=False, *, system=False):
        target = ("/system/" if system else "/system/vendor/") + path
        source = "input" + str(len(expected))
        (tmp / source).write_bytes(data)
        if replace:
            commands.append("rm " + target)
        commands.extend([f"write {source} {target}", f"set_inode_field {target} mode 0100{mode}",
                         f"set_inode_field {target} uid 0", f"set_inode_field {target} gid 0",
                         f"ea_set {target} security.selinux u:object_r:{label}:s0"])
        expected[target] = data

    if fence_composer:
        from audit_image import Ext4
        add(FENCE_SERVICE, fence_service_bytes(Ext4(disk), fence_composer), FENCE_LABEL, "755", replace=True)
    add("bin/hw/" + tee_registry.SERVER, (tmp / "bin" / tee_registry.SERVER).read_bytes(),
        "hal_keymint_default_exec", "755")
    add("lib/libhal_check.so", client.read_bytes(), "vendor_file")
    add("etc/init/mid4x10-keymint.rc", RC.encode())
    add("etc/vintf/manifest/mid4x10-keymint.xml",
        tee_registry.MANIFEST.replace(' target-level="202604"', '').encode())
    if low_rate:
        from audit_image import Ext4
        from check_audio_boot import low_rate_clip
        require(graphics or lvds_mesa, "low-rate animation requires a VM display backend")
        source = Ext4(disk)
        require(not source.read("stat", "/system/media/bootanimation.zip"), "existing boot animation")
        if not source.read("stat", "/system/media"):
            commands.extend(["mkdir /system/media", "set_inode_field /system/media mode 040755",
                             "ea_set /system/media security.selinux u:object_r:system_file:s0"])
        add("media/bootanimation.zip", low_rate_clip(), "system_file", system=True)
    if h5_client:
        fixture = Path(__file__).parent / "ram/hci_vm"
        probe = read_local(h5_client, 2 << 20)
        require(b"PASS remote AIDL HCI v1 reset and ACL echo via H5" in probe and
                b"/dev/vhci" not in probe, "expected H5-only Android client")
        add("bin/hw/mid4x10-vm-hci", probe, "vendor_mid4x10_hci_exec", "755")
        add("etc/init/mid4x10-vm-hci.rc", (fixture / "mid4x10-vm-hci.rc").read_bytes())
    if h5_client or usb or vm_wakeup:
        policy = "etc/selinux/vendor_sepolicy.cil"
        original = subprocess.check_output(["debugfs", "-R", "cat /system/vendor/" + policy, disk],
                                           stderr=subprocess.DEVNULL)
        require(original and b"vendor_mid4x10_hci" not in original, "unexpected Bluetooth client policy")
        if vm_wakeup:
            original = wakeup_guest_policy(original, power_key=bool(lvds_mesa))
        if usb:
            original = usb_guest_policy(original)
        if h5_client:
            original += b"\n" + (fixture / "h5.cil").read_bytes()
        add(policy, original, replace=True)
        # Android init compiles the split policy on the disposable SD copy.
        commands.append("rm /system/vendor/etc/selinux/precompiled_sepolicy")
    for name, line in (("etc/ueventd.rc", b"/dev/tee0 0660 root keystore"),
                       ("etc/selinux/vendor_file_contexts", b"/dev/tee0 u:object_r:tee_device:s0")):
        old = subprocess.check_output(["debugfs", "-R", "cat /system/vendor/" + name, disk],
                                      stderr=subprocess.DEVNULL)
        require(old and b"/dev/tee0" not in old, "unexpected vendor TEE configuration")
        if h5_client and name.endswith("vendor_file_contexts"):
            line += b"\n/(vendor|system/vendor)/bin/hw/mid4x10-vm-hci u:object_r:vendor_mid4x10_hci_exec:s0"
        add(name, old + b"\n" + line + b"\n", replace=True)
    if odsign:
        add("etc/init/mid4x10-odsign.rc",
            b"on property:odsign.verification.success=1 && property:odsign.verification.done=1\n"
            b"    write /dev/kmsg MID4X10-odsign-verified\n", "system_file", system=True)
    if vm_runtime:
        from audit_image import Ext4
        source = Ext4(disk)
        props = source.read("cat", "/system/build.prop")
        require(props and b"ro.hw_timeout_multiplier=" not in props and
                b"service.sf.prime_shader_cache=" not in props, "unexpected system properties")
        if vm_compact_heap:
            props = compact_heap(props)
        if vm_single_queue:
            props = single_broadcast_queue(props)
        add("build.prop", props + b"\nro.hw_timeout_multiplier=50\nservice.sf.prime_shader_cache=0\n",
            "system_file", "600", replace=True, system=True)
        board = Path(__file__).parent / "android/mid4x10"
        require(source.read("cat", "/system/etc/fstab.mid4x10") == (board / "fstab.mid4x10").read_bytes(),
                "unexpected tablet fstab")
        add("etc/fstab.mid4x10", (board / "fstab.mid4x10.vm").read_bytes(),
            "system_file", replace=True, system=True)
        feature = "etc/permissions/android.software.app_widgets.xml"
        if not source.read("stat", "/system/vendor/" + feature):
            add(feature, (aosp / "frameworks/native/data/etc/android.software.app_widgets.xml").read_bytes())
    if preopt:
        from android import build_apex_preopt
        out = product.parents[2]
        require(product == out / "target/product/mid4x10", "need matching product OUT for dex2oat")
        dest = tmp / "preopt"
        build_apex_preopt.generate(out, disk, dest, media_speed=vm_media_speed)
        for apk in build_apex_preopt.targets():
            for ext in (".odex", ".vdex"):
                name = build_apex_preopt.stem(apk) + ext
                add("framework/oat/arm/" + name, (dest / "arm" / name).read_bytes(),
                    "system_file", system=True)
    if vm_touch:
        from android.build_touch_probe import APK, SOURCE, build_fixture, host_tests
        from audit_image import Ext4
        require(graphics, "VM touch requires virtual graphics")
        root = "/system/app/MidTouchProbe"
        require(not Ext4(disk).read("stat", root), "existing touch probe")
        out = tmp / "touch-apk"
        build_fixture(aosp, product, out, SOURCE, APK, "Gesture.java", host_tests, {})
        commands.extend([f"mkdir {root}", f"set_inode_field {root} mode 040755",
                         f"ea_set {root} security.selinux u:object_r:system_file:s0"])
        add("app/MidTouchProbe/" + APK, read_local(out / APK, 1 << 20), "system_file", system=True)
    if vm_audio:
        add(AUDIO_PATH, audio, "vendor_apex_file", replace=True)
        # Match the terminating NUL on the original vendor APEX context.
        (tmp / "audio-context").write_bytes(b"u:object_r:vendor_apex_file:s0\0")
        commands.append(f"ea_set -f audio-context /system/vendor/{AUDIO_PATH} security.selinux")
    if vm_launcher:
        from audit_image import Ext4
        require(graphics, "VM launcher requires virtual graphics")
        launcher = dict(launcher_files(Ext4(graphics)))
        if preopt:
            rebuild_launcher_art(tmp, product, launcher)
        for path, data in launcher.items():
            add(path, data, "system_file", replace=True, system=True)
    if lvds_gralloc:
        from ram.mesa_files import dependencies
        require(lvds_gralloc.name == "libminigbm_gralloc.so" and
                "libdrm.so" in dependencies(lvds_gralloc), "expected ARM minigbm with DRM")
        data = read_local(lvds_gralloc, 8 << 20)
        require(b"Failed to release Rockchip master" in data, "missing Rockchip master handling")
        add("lib/" + lvds_gralloc.name, data, "same_process_hal_file", replace=True)
    if lvds_mapper:
        add("lib/hw/mapper.minigbm.so", lvds_mapper_bytes(lvds_mapper), "same_process_hal_file", replace=True)
    if graphics or lvds_mesa:
        for path, data in (lvds_libraries(lvds_mesa) if lvds_mesa else vkms_libraries(graphics)):
            add(path, data, "same_process_hal_file", replace=True)
    result = subprocess.run(["debugfs", "-w", "-f", "-", disk.resolve()], cwd=tmp,
                            input="\n".join(commands) + "\n", text=True, capture_output=True, check=True)
    require(not result.stderr.splitlines()[1:], result.stderr)
    if graphics or lvds_mesa:
        # debugfs can leave stale free block counters after replacing large libraries.
        # Preen only this newly expanded copy, then require a clean read-only check.
        require(subprocess.run(["e2fsck", "-pf", disk]).returncode in (0, 1),
                "failed to reconcile VM filesystem")
    if fence_composer:
        fs = Ext4(disk)
        target = "/system/vendor/" + FENCE_SERVICE
        fs.regular(target, executable=True)
        require(fs.label(target) == f"u:object_r:{FENCE_LABEL}:s0".encode(), "lost composer label")
    if original_wifi:
        expected["/system/" + wifi] = original_wifi
    for path, data in expected.items():
        actual = subprocess.check_output(["debugfs", "-R", "cat " + path, disk], stderr=subprocess.DEVNULL)
        require(actual == data, "failed to stage " + path)
    subprocess.run(["e2fsck", "-fn", disk], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return disk


def frames(log):
    _, started, later = log.partition(b"init: ... started service 'surfaceflinger' has pid ")
    if not started:
        return set()
    return set(re.findall(rb"MID4X10 VKMS 1024x600 planes=[1-9]\d* varied=1 crc=([0-9a-f]{8})\r?$",
                          later, re.MULTILINE))


def run(tmp, aosp, product, client, kernel, bios, timeout=120, graphics=None, framework=False, dual=False,
        boot_hmac=False, vm_runtime=False, odsign=False, ams_ready=False, first_user=False, boot_completed=False,
        vm_launcher=False, preopt=False, desktop=False, vm_audio=None, vm_compact_heap=False, vm_touch=None,
        split_monitor=False, vm_touch_resume=False, trace_dropbox=False, audio_wake=False, poll_idle=False,
        vm_touch_fault=False, loop_watch=None):
    disk = stage(tmp, aosp, product, client, graphics, vm_runtime=vm_runtime, odsign=odsign,
                 vm_launcher=vm_launcher, preopt=preopt, vm_audio=vm_audio, vm_compact_heap=vm_compact_heap,
                 vm_touch=vm_touch)
    card, uid = sd_card.make_card(tmp, disk, metadata=True, data_size=4096 * sd_card.MIB)
    ram = tmp / "ram.gz"
    extra = []
    if vm_touch:
        extra = system_disk.input_modules(vm_touch[0], touch=vm_touch[1], touch_once=True,
                                          touch_resume=vm_touch_resume, touch_fault=vm_touch_fault)
    ram.write_bytes(system_disk.first_stage((product / "ramdisk/init").read_bytes(), sd=True,
                                             metadata=True, extra=extra))
    args = secure_guest.BOOTARGS + (" nohlt" if poll_idle else "")
    args += " printk.devkmsg=on androidboot.hardware=mid4x10 androidboot.boot_part_uuid=" + uid

    def observed(log):
        if desktop:
            return (re.search(rb"^MID4X10-window-error\r*\n", log, re.M)
                    or (not vm_touch and re.search(rb"^MID4X10-window-end\r*\n", log, re.M))
                    or b"FATAL EXCEPTION IN SYSTEM PROCESS" in log
                    or b"init: Service 'zygote' (pid " in log)
        if first_user or boot_completed:
            marker = (rb"Finished processing BOOT_COMPLETED for u0" if boot_completed
                      else rb"Successfully initialized synthetic password for user 0")
            return (re.search(marker + rb"\r*\n", log)
                    or b"FATAL EXCEPTION IN SYSTEM PROCESS" in log
                    or b"init: Service 'zygote' (pid " in log)
        if framework or ams_ready:
            event = b"boot_progress_ams_ready" if ams_ready else b"boot_progress_system_run"
            return (re.search(rb"I/" + event + rb"\( *\d+\): \d+\r*\n", log) and len(frames(log)) >= 2
                    or b"init: Service 'zygote' (pid " in log
                    or b"init: Service 'surfaceflinger' (pid " in log)
        if odsign:
            return ((b"On-device signing done." in log and b"MID4X10-odsign-verified" in log)
                    or b"Could not create keystore key" in log)
        if boot_hmac:
            return b"Trying to retrieve existing keystore key..." in log or b"Failed to create new HMAC key" in log
        if graphics:
            return len(frames(log)) >= 2 or b"init: Service 'surfaceflinger' (pid " in log
        return b"started service 'surfaceflinger' has pid " in log

    logcat = framework or ams_ready or first_user or boot_completed or boot_hmac or odsign

    def boot(touch=None):
        return secure_guest.boot(tmp, bios, kernel, ram, args, card=card, timeout=timeout, rng=True,
                                 stop=observed, framework=logcat or desktop, dual=dual, desktop=desktop,
                                 touch=touch, split_monitor=split_monitor, trace_dropbox=trace_dropbox,
                                 audio_wake=audio_wake, loop_watch=loop_watch)

    if vm_touch:
        from tee_touch import Touch
        with tempfile.TemporaryDirectory(dir="/tmp") as sockets:
            probe = Touch(Path(sockets) / "touch.qmp", verify_desktop,
                          resume=vm_touch_resume, fault=vm_touch_fault)
            normal, secure = boot(probe)
            require(probe.complete(normal), "incomplete MotionEvent probe")
            print("PASS: GSL3670 profile and focused Android MotionEvent gesture")
            return normal, secure
    return boot()


def verify(normal, secure):
    require(b"Panic" not in secure and b"optee: initialized driver" in normal, "TEE initialization failed")
    for marker in (b"SharedSecret single-participant check returned",
                   b"KeyMint confirmed early boot ended", b"KeyMint accepted MODULE_HASH"):
        require(secure.count(b"I/TA: MID4X10 " + marker) == 1, "missing or repeated TA event")
    require(b"Kernel panic" not in normal and b"reboot: Restarting" not in normal,
            "guest restarted or panicked")
    for service in (b"vendor.mid4x10-keymint", b"keystore2", b"zygote", b"surfaceflinger"):
        starts = re.findall(rb"init: \.\.\. started service '" + re.escape(service) + rb"' has pid (\d+)", normal)
        # The temporary console disappears on failure. Preserve only init's
        # bounded exit fields, never arbitrary guest log text.
        marker = b"init: Service '" + service + b"' (pid "
        if marker in normal:
            detail = re.search(rb"(?:\[ *[0-9]+\.[0-9]+\] )?" + re.escape(marker) +
                               rb"[0-9]{1,10}\) (?:received (?:SIG[A-Z0-9]{1,12}|signal [0-9]{1,3})|"
                               rb"exited with status [0-9]{1,3})\b", normal)
            raise ValueError(detail[0].decode() if detail else "unstable " + service.decode())
        require(len(starts) == 1, f"expected one {service.decode()} start, saw {len(starts)}")
        if service == b"vendor.mid4x10-keymint":
            caller = b"servicemanager: Caller(pid=" + starts[0] + b",uid=9999,sid=u:r:hal_keymint_default:s0)"
            for interface in (b"keymint.IKeyMintDevice", b"sharedsecret.ISharedSecret"):
                require(caller + b" Found android.hardware.security." + interface +
                        b"/default in device VINTF manifest." in normal, "missing HAL manifest lookup")
    require(re.search(rb"init: Service 'exec \d+ \(/system/bin/vdc keymaster earlyBootEnded\)' "
                      rb"\(pid \d+\) exited with status 0 waiting", normal), "vdc did not succeed")
    require(b"apexd: Marking APEXd as activated" in normal, "APEX activation missing")


def check_system_crash(log):
    """Report a known Android crash before checking later boot milestones."""
    if b"FATAL EXCEPTION IN SYSTEM PROCESS" not in log:
        return
    # Match the same process and adjacent exception lines. Never relay
    # arbitrary exception text, package paths or application data.
    timeout = re.search(
        rb"^E/AndroidRuntime\( *(\d+)\): \*\*\* FATAL EXCEPTION IN SYSTEM PROCESS: FinalizerWatchdogDaemon\r*\n"
        rb"E/AndroidRuntime\( *\1\): java\.util\.concurrent\.TimeoutException: android\.content\.res\."
        rb"(AssetManager|ApkAssets)\.finalize\(\) timed out after 10 seconds\r*\n"
        rb"E/AndroidRuntime\( *\1\): \s*at android\.content\.res\.\2\.nativeDestroy\(Native Method\)\r*$",
        log, re.M)
    if timeout and re.search(rb"^I/boot_progress_system_run\( *" + timeout[1] + rb"\): \d+\r*$",
                             log[:timeout.start()], re.M):
        raise ValueError(f"system_server crashed during {timeout[2].decode()}.finalize (10s timeout in nativeDestroy)")
    connectivity = re.search(
        rb"^E/AndroidRuntime\( *(\d+)\): \*\*\* FATAL EXCEPTION IN SYSTEM PROCESS: android\.display\r*\n"
        rb"E/AndroidRuntime\( *\1\): java\.lang\.RuntimeException: Failed to boot service "
        rb"com\.android\.server\.ConnectivityServiceInitializer: onBootPhase threw an exception during phase 1000\r*$",
        log, re.M)
    if connectivity and re.search(rb"^I/boot_progress_system_run\( *" + connectivity[1] + rb"\): \d+\r*$",
                                  log[:connectivity.start()], re.M):
        message = "system_server crashed during ConnectivityServiceInitializer boot phase 1000"
        prefix = rb"E/AndroidRuntime\( *" + connectivity[1] + rb"\): "
        # Stay inside this exact exception. Truncated and interleaved stacks
        # can prove the boot phase but cannot attribute the timeout.
        if re.match(rb"\n(?:" + prefix + rb"\tat [^\r\n]+\r*\n){1,64}" + prefix
                    + rb"Caused by: com\.android\.server\.bluetooth\.jarjar\.kotlinx\.coroutines\."
                      rb"TimeoutCancellationException: Timed out waiting for 10000 ms\r*$",
                    log[connectivity.end():], re.M):
            message += " (Bluetooth coroutine timeout after 10s)"
        raise ValueError(message)
    raise ValueError("system_server crashed")


def framework_start(log, *, ams_ready=False):
    """Match events from init's Zygote and its own system_server child."""
    def one(pattern):
        found = list(re.finditer(pattern, log, re.MULTILINE))
        require(len(found) == 1, "missing or repeated framework event " + pattern.decode())
        return found[0]

    init = one(rb"init: \.\.\. started service 'zygote' has pid ([1-9]\d*)\b")
    parent = init[1]
    pid = rb"\( *" + parent + rb"\): "
    start = one(rb"^I/boot_progress_preload_start" + pid + rb"(\d+)\r*$")
    end = one(rb"^I/boot_progress_preload_end" + pid + rb"(\d+)\r*$")
    fork = one(rb"^I/Zygote *" + pid + rb"System server process ([1-9]\d*) has been created\r*$")
    require(fork[1] != parent, "invalid system_server PID")
    child = rb"\( *" + fork[1] + rb"\): "
    entered = one(rb"^I/SystemServer *" + child + rb"Entered the Android system server!\r*$")
    run = one(rb"^I/boot_progress_system_run" + child + rb"(\d+)\r*$")
    require(init.start() < start.start() < end.start() < fork.start() < entered.start() < run.start()
            and int(start[1]) < int(end[1]) <= int(run[1]), "out-of-order framework events")
    check_system_crash(log)
    if ams_ready:
        packages = one(rb"^I/boot_progress_pms_ready" + child + rb"(\d+)\r*$")
        ready = one(rb"^I/ActivityManager *" + child + rb"System now ready\r*$")
        apps = one(rb"^I/boot_progress_ams_ready" + child + rb"(\d+)\r*$")
        require(run.start() < packages.start() < ready.start() < apps.start()
                and int(run[1]) <= int(packages[1]) <= int(apps[1]), "out-of-order service readiness")
        require(b"WATCHDOG KILLING SYSTEM PROCESS" not in log, "system_server watchdog")
        return int(apps[1])
    return int(run[1])


def poll_cpu_report(dual):
    """Report the inherited scheduling constraint without changing host affinity."""
    allowed = len(os.sched_getaffinity(0))
    guests = 2 if dual else 1
    summary = f"Idle polling: {guests} virtual CPU(s), {allowed} allowed host logical CPU(s)"
    if allowed < guests:
        return "WARNING: " + summary + ". Shared host time can distort service deadlines."
    return summary


def verify_idle_poll(log):
    """Check the disposable VM command line and reported kernel stalls."""
    lines = re.findall(rb"^\[ *[0-9.]+\] Kernel command line: (.+)$", log, re.M)
    require(len(lines) == 1 and lines[0].split().count(b"nohlt") == 1
            and b"hlt" not in lines[0].split(), "expected one VM nohlt option")
    require(not re.search(rb"Unknown kernel command line parameters.*\bnohlt\b", log),
            "guest kernel rejected nohlt")
    require(not RCU_STALL.search(log),
            "RCU stall in idle polling guest")


def verify_dropbox(log):
    """Check the CPU warning in the same early system_server boot as the service start."""
    framework_start(log, ams_ready=True)
    starts = list(re.finditer(rb"^I/boot_progress_system_run\( *(\d+)\): \d+\r?$", log, re.M))
    require(len(starts) == 1, "expected one system_server boot")
    pid = starts[0][1]
    child = rb" *\( *" + pid + rb"\): "
    service = rb"I/SystemServiceManager" + child + rb"Starting com\.android\.server\."
    warning = rb"Failed to initialize CPU info reader\."
    events = (service + rb"cpu\.CpuMonitorService", rb"E/CpuMonitorService" + child + warning + rb".*",
              rb"I/am_wtf" + child + rb"\[0," + pid + rb",system_server,-1,CpuMonitorService," + warning + rb".*\]",
              service + rb"DropBoxManagerService", rb"I/boot_progress_ams_ready" + child + rb"\d+")
    position = starts[0].end()
    for event in events:
        hits = list(re.finditer(rb"^" + event + rb"\r?$", log, re.M))
        require(len(hits) == 1 and hits[0].start() >= position,
                "missing, repeated or out-of-order DropBox evidence: " + event.decode())
        position = hits[0].end()
    require(b"No service published for: dropbox" not in log[:position] and
            b"Manager wrapper not available: dropbox" not in log[:position],
            "missing DropBox service reported during startup")


def verify_first_user(log, secure):
    framework_start(log, ams_ready=True)
    ready = re.search(rb"^I/boot_progress_ams_ready\( *([1-9]\d*)\): \d+\r*$", log, re.M)
    require(ready is not None, "missing AMS event")
    prefix = rb"^I/LockSettingsService *\( *" + ready[1] + rb"\): "
    start = re.search(prefix + rb"Initializing synthetic password for user 0\r*$", log, re.M)
    end = re.search(prefix + rb"Successfully initialized synthetic password for user 0\r*$", log, re.M)
    require(start and end and ready.start() < start.start() < end.start(), "first-user initialization failed")
    require(b"I/TA: MID4X10 AES protector imported" in secure, "missing OP-TEE AES import")
    return ready[1], end.end()


def verify_boot_completed(log, secure):
    pid, initialized = verify_first_user(log, secure)
    child = rb"\( *" + pid + rb"\): "
    screen = re.search(rb"^I/boot_progress_enable_screen" + child + rb"(\d+)\r*$", log, re.M)
    user = secure_guest.user_unlock(log, pid)
    completed = re.search(rb"^I/UserController *" + child
                          + rb"Finished processing BOOT_COMPLETED for u0\r*$", log, re.M)
    require(screen and user and completed and initialized < user.start() < completed.start()
            and screen.start() < completed.start(), "incomplete user 0 boot")
    require(b"init: processing action (sys.boot_completed=1) from " in log[:completed.start()],
            "missing init boot property")
    bound = re.search(rb"^I/am_proc_bound" + child + rb"\[0,([1-9]\d*),com\.android\.launcher3\]\r*$",
                      log[:completed.start()], re.M)
    require(bound and not re.search(rb"^I/am_proc_died" + child + rb"\[0," + bound[1] + rb",",
                                    log[bound.end():], re.M), "missing or dead Launcher3 process")
    return int(screen[1])


def verify_audio(log):
    """Check audio service continuity through the desktop sample, independently of focus."""
    from check_framework_boot import service_pid

    sample = re.search(rb"^MID4X10-window-start\r*$", log, re.M)
    require(sample and re.search(rb"^MID4X10-window-end\r*$", log[sample.end():], re.M),
            "missing desktop audio observation boundary")
    core = b"core.IModule/default"
    effects = b"effect.IFactory/default"
    pids = set()
    for name, domain, interfaces in (
            (b"vendor.audio-hal-aidl", b"hal_audio_default", (core,)),
            (b"vendor.audio-effect-hal-aidl", b"hal_audio_default", (effects,)),
            (b"audioserver", b"audioserver", (core, effects))):
        pid = service_pid(log, name)
        require(pid not in pids, "reused audio service PID")
        pids.add(pid)
        start = log.index(b"init: ... started service '" + name + b"' has pid " + pid)
        for interface in interfaces:
            lookup = (b"servicemanager: Caller(pid=" + pid + b",uid=1041,sid=u:r:" + domain
                      + b":s0) Found android.hardware.audio." + interface + b" in device VINTF manifest.")
            require(lookup in log[start:sample.start()], "missing audio lookup by " + name.decode())


def verify_audio_wake(log):
    """Require the original audioserver to dispatch both screen transitions."""
    from check_framework_boot import service_pid

    pid = service_pid(log, b"audioserver")
    done = re.search(rb"^I/UserController *\( *\d+\): Finished processing BOOT_COMPLETED for u0\r?$", log, re.M)
    awake = re.search(rb"^MID4X10-awake\r?$", log, re.M)
    require(done and awake and done.end() < awake.start(), "missing audio wake boundaries")
    for state, segment in ((b"off", log[:done.start()]), (b"on", log[done.end():awake.start()])):
        seen = re.findall(rb"^ *\d+\.\d+ +" + pid + rb" +(\d+) D DeviceHalAidl: \[([^\]]+)\] "
                          rb'setParameters: parameters: "screen_state=' + state + rb'"\r?$', segment, re.M)
        require(len(seen) == 3 and len({tid for tid, _ in seen}) == 1 and
                {module for _, module in seen} == {b"default", b"r_submix", b"bluetooth"},
                "missing or repeated audio screen state " + state.decode())


def launcher_frame_ms(log, pid, uid):
    """Optional AOSP ApplicationStartInfo sample. A service start is not a home launch."""
    from check_launch import HOME, SHORT

    lines = log.splitlines()
    if lines.count(b"MID4X10-start-info") != 1 or lines.count(b"MID4X10-end-info") != 1:
        return None
    sample = lines[lines.index(b"MID4X10-start-info") + 1:lines.index(b"MID4X10-end-info")]
    if any(b"Permission Denial" in line or b"DUMP TIMEOUT" in line for line in sample):
        return None
    # ApplicationStartInfo has no activity token. Only accept one activity in
    # the package history and require the matching launcher process and intent.
    records = re.split(rb"^ +ApplicationStartInfo #\d+:$", b"\n".join(sample), flags=re.M)[1:]
    activities = [record for record in records if b"reason=START ACTIVITY" in record]
    if len(activities) != 1:
        return None
    record = activities[0]
    identity = b" pid=" + pid + b" realUid=" + uid + b" packageUid=" + uid + b" definingUid=" + uid + b" user=0"
    intent = b" intent=Intent { act=android.intent.action.MAIN cat=[android.intent.category.HOME] cmp=" + SHORT + b" }"
    package = b" package=" + HOME + b" process=" + HOME + b" startupState=2 reason=START ACTIVITY "
    if identity not in record.splitlines() or intent not in record.splitlines() or not re.search(
            rb"^" + re.escape(package) + rb"startType=(COLD|WARM|HOT) launchMode=\d+ wasForceStopped=false"
            rb"( startComponent=ACTIVITY)?$", record, re.M):
        return None
    times = re.findall(rb"^ timestamps: (.*)$", record, re.M)
    if len(times) != 1 or not all(re.fullmatch(rb"\d{1,3}=\d{1,19}", item) for item in times[0].split()):
        return None
    pairs = re.findall(rb"(\d+)=(\d+)", times[0])
    stamps = dict(pairs)
    if len(pairs) != len(stamps) or not {b"0", b"4"} <= stamps.keys():
        return None
    # START_TIMESTAMP_LAUNCH and START_TIMESTAMP_FIRST_FRAME use uptime nanos.
    start, end = int(stamps[b"0"]), int(stamps[b"4"])
    return (end - start) // 1_000_000 if 0 < start < end else None


def verify_desktop(log):
    """Check the final window dump after verify_boot_completed has passed."""
    completed = list(re.finditer(rb"^I/UserController *\( *(\d+)\): Finished processing BOOT_COMPLETED for u0\r*$",
                                log, re.M))
    require(len(completed) == 1, "expected one user 0 callback")
    server = completed[0][1]
    dump = re.search(rb"^MID4X10-window-start\r*\n(.*?)^MID4X10-window-end\r*$", log, re.M | re.S)
    require(dump and completed[0].end() < dump.start(), "missing final window observation")

    wake = re.findall(rb"^MID4X10-wake-result=(.*)$", log, re.M)
    if len(wake) == 1 and wake[0].rstrip(b"\r") == b"1":
        # The original wake failure remains fatal even when HOME catches up.
        _desktop_sample(log, server, dump)
        raise ValueError("VM wake or focus check failed despite a valid final desktop")
    if wake:
        require(len(wake) == 1 and wake[0].rstrip(b"\r") == b"0", "VM wake or focus check failed")

    return _desktop_sample(log, server, dump)


def verify_early_home(log, *, web_launcher=None, web_preopt=False):
    """A second independent window sample, never a substitute for user boot completion."""
    from ram.secure_guest import early_home_server
    require(not web_preopt or web_launcher is not None, "WebProbe audit requires launcher profile")
    # A kernel USB message can arrive between the last byte of the
    # complete shell marker and its newline. Preserve both records.
    log = re.sub(rb"^(MID4X10-early-window-end)(?=\[ *\d+\.\d{6}\] read descriptors\r?$)",
                 rb"\1\n", log, flags=re.M)
    dumps = list(re.finditer(rb"^MID4X10-early-window-start\r*\n(.*?)^MID4X10-early-window-end\r*$",
                             log, re.M | re.S))
    require(len(dumps) == 1, "expected one early window observation")
    dump = dumps[0]
    wake = list(re.finditer(rb"^MID4X10-wake-result=0\r*$", log[:dump.start()], re.M))
    require(len(wake) == 1, "early focus check failed")
    server = early_home_server(log[:wake[0].start()])
    require(server and not re.search(rb"^I/UserController *\( *\d+\): Finished processing BOOT_COMPLETED for u0\r*$",
                                     log[:dump.end()], re.M), "missing early home interval")
    if web_launcher is not None:
        from check_preopt import audit
        ready = list(re.finditer(rb"^I/boot_progress_ams_ready\( *(\d+)\): \d+\r*$", log, re.M))
        require(len(ready) == 1 and ready[0][1] == server, "ambiguous AMS readiness")
        prefix = log[:ready[0].start()]
        require(re.search(rb"^I/PackageManager *\( *" + server + rb"\): Starting boot dexopt for reason first-boot\r*$",
                          prefix, re.M), "launcher dexopt belongs to a different server")
        audit(prefix.decode(errors="replace").splitlines(), True, brief=True, web_launcher=web_launcher,
              web_preopt=web_preopt)
    return _desktop_sample(log, server, dump)


def _desktop_sample(log, server, dump):
    from check_launch import CLASS, HOME, SHORT, UI, check_windows

    child = rb"\( *" + server + rb"\): "

    def process(package):
        starts = list(re.finditer(rb"^I/am_proc_start" + child + rb"\[0,([1-9]\d*),(\d+),"
                                  + re.escape(package) + rb",", log, re.M))
        require(len(starts) == 1, "missing or repeated start of " + package.decode())
        pid, uid = starts[0].groups()
        require(re.search(rb"^I/am_proc_bound" + child + rb"\[0," + pid + b"," + re.escape(package)
                          + rb"\]\r*$", log[starts[0].end():dump.start()], re.M), "missing process binding")
        require(not re.search(rb"^I/am_proc_died" + child + rb"\[0," + pid + rb",", log, re.M),
                "desktop process exited")
        # A fatal log can precede ActivityManager reporting the process death.
        require(not re.search(rb"^E/AndroidRuntime\( *" + pid + rb"\): FATAL EXCEPTION:",
                              log[starts[0].end():], re.M), "fatal desktop exception")
        return pid, uid

    ui, launcher = process(UI), process(HOME)
    require(len({server, ui[0], launcher[0]}) == 3, "reused PID")
    # The serial shell may leave its idle prompt immediately before logcat.
    # Accept only that literal prefix, never echoed command text.
    wm = rb"^(?:console:/ \$ )?I/wm_"
    # printk can insert a full audit rate-limit pair before the event's
    # newline. Do not recover partial activities or consume the audit records.
    audit = (rb"\[ *\d+\.\d{6}\] audit: audit_lost=\d+ audit_rate_limit=\d+ audit_backlog_limit=\d+\r?\n"
             rb"\[ *\d+\.\d{6}\] audit: rate limit exceeded\r?\n")
    restart = wm + rb"restart_activity" + child + rb"\[0,(\d+),(\d+)," + re.escape(SHORT) + rb"\]"
    activities = list(re.finditer(restart + rb"(?=(?:" + audit + rb")?\r*$)", log[:dump.start()], re.M))
    require(activities, "missing home activity")
    token, task = activities[-1].groups()
    require(re.search(wm + rb"on_top_resumed_gained_called\( *" + launcher[0] + rb"\): \[" + token
                      + b"," + re.escape(CLASS) + b",", log[activities[-1].end():dump.start()], re.M),
            "missing top-resumed launcher")
    # A complete server warning can land before the shell's newline.
    # Require the displaced newline too. Keep the warning and any duplicate fields.
    warning = (rb"^    isOnScreen=true(?=W/ActivityManager" + child
               + rb"Slow operation: [0-9]+ms so far, now at attachApplicationLocked: "
               rb"after updateLruProcessLocked\r?\n\r?\n)")
    windows = re.sub(warning, rb"\g<0>\n", dump[1], flags=re.M)
    # A cached-process eviction can interrupt both fields during the same
    # dump. Match the child PID across Zygote, ActivityManager and events.
    # Preserve the records and refuse to reconstruct a desktop process death.
    zygotes = re.findall(rb"^I/boot_progress_preload_start\( *(\d+)\): \d+\r*$", log[:dump.start()], re.M)
    if len(zygotes) == 1:
        focus = (rb"^  mCurrentFocus=Window\{[a-f0-9]+ u0 " + re.escape(HOME + b"/" + CLASS)
                 + rb"\}(?=I/Zygote *\( *" + zygotes[0] + rb"\): Process ([1-9]\d*) "
                 rb"exited due to signal 9 \(Killed\)\r?\n\r?\n)")
        exits = list(re.finditer(focus, windows, re.M))
        if len(exits) == 1 and exits[0][1] not in (server, ui[0], launcher[0], zygotes[0]):
            pid = exits[0][1]
            visible = (rb"^    isVisible=true(?=I/ActivityManager" + child
                       + rb"Process ([\w.:]+) \(pid " + pid + rb"\) has died: cch +(?:\+\d+ )?CEM *\r?\n"
                       rb"I/am_proc_died" + child + rb"\[0," + pid + rb",\1,9\d\d,19\]\r?\n"
                       rb"(?:I/(?:ActivityManager|am_proc_died)" + child + rb"[^\r\n]+\r?\n){0,2}\r?\n)")
            deaths = list(re.finditer(visible, windows, re.M))
            if len(deaths) == 1 and deaths[0][1] not in (UI, HOME) and exits[0].end() < deaths[0].start():
                for match in (deaths[0], exits[0]):
                    windows = windows[:match.end()] + b"\n" + windows[match.end():]
    check_windows(windows, ui, launcher, token, task)

    # Only warm and cold transitions emit the event. An independent
    # ApplicationStartInfo record may retain a first-frame timestamp.
    if len(activities) == 1:
        draws = list(re.finditer(rb"^I/wm_activity_launch_time" + child + rb"\[0," + token
                                 + b"," + re.escape(SHORT) + rb",(\d+)\]\r*$", log[:dump.start()], re.M))
        sample = launcher_frame_ms(log[activities[0].end():dump.start()], *launcher)
        if len(draws) == 1 and draws[0].start() > activities[0].end():
            delay = int(draws[0][1])
            return delay if sample is None or sample == delay else None
        if not draws:
            return sample
    return None


def verify_preopt(log, *, touch=False):
    from check_preopt import audit
    audit(log.decode(errors="replace").splitlines(), candidate=True, brief=True, touch=touch)


def verify_hmac(log, secure):
    def caller(service):
        pids = re.findall(rb"init: \.\.\. started service '" + service + rb"' has pid ([1-9]\d*)\b", log)
        require(len(pids) == 1, "missing or repeated " + service.decode())
        return rb"I/" + service + rb" *\( *" + pids[0] + rb"\): "

    ks = caller(b"keystore2")
    od = caller(b"odsign")
    require(re.search(ks + rb".*security_level=r#SOFTWARE, deny_later_strategy=EarlyBootOnly", log)
            and re.search(ks + rb".*Read keystore.boot_level value BootLevel\(30\)", log),
            "missing software boot-level key cache")
    first = re.search(od + rb"Existing HMAC key not found or invalid, creating new key", log)
    second = re.search(od + rb"Trying to retrieve existing keystore key\.\.\.", log)
    require(first and second and first.start() < second.start() and b"Failed to create new HMAC key" not in log,
            "odsign did not advance beyond HMAC generation")
    early, marker, late = secure.partition(b"I/TA: MID4X10 KeyMint confirmed early boot ended")
    pattern = rb"I/TA: MID4X10 boot (?:HMAC|signing) (generated|begin|finish)\b"
    require(marker and re.findall(pattern, early) == [b"generated", b"begin", b"finish"]
            and re.findall(pattern, late)[:1] == [b"generated"], "missing OP-TEE HMAC sequence")


def verify_odsign(log, secure):
    verify_hmac(log, secure)
    pid = re.search(rb"init: \.\.\. started service 'odsign' has pid (\d+)", log)[1]
    prefix = rb"I/odsign *\( *" + pid + rb"\): "
    init = re.search(prefix + rb"Initialized Keystore key\.", log)
    done = re.search(prefix + rb"On-device signing done\.", log)
    require(init and done and init.start() < done.start(), "odsign did not complete")
    require(re.search(rb"\] MID4X10-odsign-verified\r*$", log, re.M),
            "missing odsign verification success and done properties")
    _, cert, after = secure.partition(b"I/TA: MID4X10 odsign RSA certificate generated")
    require(cert and cert not in after and
            re.findall(rb"I/TA: MID4X10 boot signing (begin|finish)\b", after)[:4]
            == [b"begin", b"finish"] * 2, "missing certificate or subsequent signing operations")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "product", "kernel", "bios", "client"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--vm-graphics", type=Path, help="local raw VM system image with VKMS drivers")
    parser.add_argument("--preopt", action="store_true", help="preverify and check ART reuse of the 21 APEX APKs")
    parser.add_argument("--vm-launcher", action="store_true", help="stage the pinned fixed VM launcher and ARM ART pair")
    parser.add_argument("--vm-audio", type=Path, help="stage the pinned RK3126 audio APEX and check continuity")
    parser.add_argument("--vm-audio-wake", action="store_true",
                        help="wait 100 seconds after boot broadcast and check audio screen-state dispatch")
    parser.add_argument("--audio-continuity", action="store_true",
                        help="also check audio service launches and VINTF lookups through --desktop")
    parser.add_argument("--desktop", action="store_true", help="check the focused launcher and drawn status bar")
    parser.add_argument("--boot-completed", action="store_true", help="wait for user 0 broadcast completion")
    parser.add_argument("--first-user", action="store_true", help="extend --ams-ready through LockSettings setup")
    parser.add_argument("--ams-ready", action="store_true", help="extend --framework to ActivityManager readiness")
    parser.add_argument("--framework", action="store_true", help="observe system_server via VM serial logcat")
    parser.add_argument("--verify-dropbox", action="store_true",
                        help="require the early CPU warning without recursive DropBox reports through --ams-ready")
    parser.add_argument("--verify-boringssl", action="store_true",
                        help="check regular ARM32 init files and all three self-test exits")
    parser.add_argument("--split-monitor", action="store_true",
                        help="use a --virt-split or --virt-rkram build directory in place of the TF-A BIOS")
    parser.add_argument("--dual", action="store_true", help="use two CPUs with matching --dual firmware")
    parser.add_argument("--boot-hmac", action="store_true", help="verify boot-level and odsign HMAC on fresh data")
    parser.add_argument("--odsign", action="store_true", help="verify fresh odsign certificate and success properties")
    parser.add_argument("--vm-runtime", action="store_true", help="apply the QEMU timing and storage profile")
    parser.add_argument("--vm-watch-loop", action="store_true",
                        help="fail on RCU stalls or a 3 s scheduling gap in QEMU's main thread (Linux)")
    parser.add_argument("--vm-poll-idle", action="store_true",
                        help="request nohlt in QEMU and reject reported RCU stalls (busy-waits on idle)")
    parser.add_argument("--vm-compact-heap", action="store_true",
                        help="test 1 GiB ART free-space targets in the temporary VM system")
    parser.add_argument("--vm-touch", nargs=2, type=Path, metavar=("MODULES", "FIRMWARE"),
                        help="send a one-shot QEMU Silead gesture after the desktop check")
    parser.add_argument("--vm-touch-resume", action="store_true",
                        help="exercise Silead suspend and resume callbacks before --vm-touch")
    parser.add_argument("--vm-touch-fault", action="store_true",
                        help="include failed reset and recovery with --vm-touch-resume")
    args = parser.parse_args()
    if args.vm_touch_fault and not args.vm_touch_resume:
        parser.error("--vm-touch-fault requires --vm-touch-resume")
    if args.vm_poll_idle:
        print(poll_cpu_report(args.dual), flush=True)
    if args.vm_touch_resume and not args.vm_touch:
        parser.error("--vm-touch-resume requires --vm-touch")
    if args.verify_boringssl:
        import check_boringssl_boot
        if not args.vm_graphics:
            parser.error("--verify-boringssl requires --vm-graphics to observe late init actions")
        check_boringssl_boot.check_files(args.product)
    if args.split_monitor and (args.dual or not args.bios.is_dir()):
        parser.error("--split-monitor requires a single CPU and a virtual monitor build directory")
    if args.vm_touch:
        args.desktop = True
    if args.vm_compact_heap and not args.vm_runtime:
        parser.error("--vm-compact-heap requires --vm-runtime")
    if args.vm_launcher and not args.vm_graphics:
        parser.error("--vm-launcher requires --vm-graphics")
    if args.vm_runtime and not args.vm_graphics:
        parser.error("--vm-runtime requires --vm-graphics")
    if args.preopt or args.verify_dropbox:
        args.ams_ready = True
    if args.vm_audio or args.vm_audio_wake:
        args.audio_continuity = True
    if args.audio_continuity:
        args.desktop = True
    if args.desktop:
        args.boot_completed = True
    if args.boot_completed:
        args.first_user = True
    if args.first_user:
        args.ams_ready = True
    if args.ams_ready:
        args.framework = True
    if args.odsign:
        args.boot_hmac = True
    if args.boot_hmac and args.vm_graphics and not args.framework:
        parser.error("combine --boot-hmac and --vm-graphics with --framework")
    if args.framework and not args.vm_graphics:
        parser.error("--framework requires --vm-graphics")
    watch = None
    if args.vm_watch_loop:
        from ram.loop_watch import MainLoop
        watch = MainLoop()
    with tempfile.TemporaryDirectory() as tmp:
        normal, secure = run(Path(tmp), args.aosp.resolve(), args.product.resolve(), args.client.resolve(),
                             args.kernel.resolve(), args.bios.resolve(), timeout=args.timeout,
                             graphics=args.vm_graphics, framework=args.framework, dual=args.dual,
                             boot_hmac=args.boot_hmac, vm_runtime=args.vm_runtime, odsign=args.odsign,
                             ams_ready=args.ams_ready, first_user=args.first_user, boot_completed=args.boot_completed,
                             vm_launcher=args.vm_launcher, preopt=args.preopt, desktop=args.desktop, vm_audio=args.vm_audio,
                             vm_compact_heap=args.vm_compact_heap, vm_touch=args.vm_touch,
                             vm_touch_resume=args.vm_touch_resume, vm_touch_fault=args.vm_touch_fault,
                             split_monitor=args.split_monitor,
                             trace_dropbox=args.verify_dropbox, audio_wake=args.vm_audio_wake,
                             poll_idle=args.vm_poll_idle, loop_watch=watch)
        verify(normal, secure)
        if args.verify_boringssl:
            check_boringssl_boot.verify(normal)
            print("PASS: ARM32 vendor, system and Conscrypt BoringSSL self-tests")
        if args.odsign:
            verify_odsign(normal, secure)
            print("PASS: HMAC, RSA certificate, odsign completion and verification properties")
        elif args.boot_hmac:
            verify_hmac(normal, secure)
            print("PASS: early boot HMAC operation and odsign HMAC generation")
        if args.dual:
            require(b"smp: Brought up 1 node, 2 CPUs" in normal, "secondary CPU did not start")
            print("PASS: two online CPUs at kernel startup")
        if args.vm_graphics:
            require(len(frames(normal)) >= 2, "missing distinct VKMS frames")
            print("PASS: distinct nonuniform 1024x600 VKMS frames")
        if args.framework:
            print("PASS: system_server at", framework_start(normal), "ms elapsed since boot")
        if args.ams_ready:
            print("PASS: ActivityManager ready at", framework_start(normal, ams_ready=True), "ms since boot")
        if args.verify_dropbox:
            verify_dropbox(normal)
            print("PASS: original CPU warning and am_wtf retained, no recursive DropBox error observed")
        if args.preopt:
            verify_preopt(normal, touch=bool(args.vm_touch))
            print("PASS: ART used the 21 preverified APEX APKs")
        if args.boot_completed:
            print("PASS: user 0 BOOT_COMPLETED, Launcher3 bound, screen enabled at",
                  verify_boot_completed(normal, secure), "ms since boot")
            if args.desktop:
                delay = verify_desktop(normal)
                if delay is not None:
                    print("Launcher3 windowsDrawnDelayMs:", delay)
                else:
                    print("Launcher3 window draw latency unavailable")
                print("PASS: focused Launcher3 and drawn status bar from the original processes")
                if args.audio_continuity:
                    verify_audio(normal)
                    print("PASS: core and effects lookups with no observed audio service restart")
                if args.vm_audio_wake:
                    verify_audio_wake(normal)
                    print("PASS: screen off and on dispatched to all three audio modules")
        elif args.first_user:
            verify_first_user(normal, secure)
            print("PASS: first-user synthetic password initialized with OP-TEE AES import")
        if watch is not None:
            watch.verify(normal)
        if args.vm_poll_idle:
            verify_idle_poll(normal)
            print("PASS: VM requested nohlt with no observed RCU stall")
    print("PASS: OP-TEE diagnostic HAL, vdc earlyBootEnded, APEX, Zygote and SurfaceFlinger PIDs")


if __name__ == "__main__":
    main()
