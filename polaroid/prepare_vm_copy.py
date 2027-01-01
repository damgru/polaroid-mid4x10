#!/usr/bin/env python3
"""Make a private, unshared ext4 working copy of a trusted Android VM image."""
import argparse
import hashlib
import os
import re
import shutil
from pathlib import Path
import subprocess
import tempfile

from check_stock import read_local, require
from image_boot import raw_system


def shared(image):
    header = subprocess.check_output(["dumpe2fs", "-h", image], stderr=subprocess.PIPE,
                                     env=dict(os.environ, LC_ALL="C"))
    lines = [line for line in header.splitlines() if line.startswith(b"Filesystem features:")]
    require(len(lines) == 1, "cannot determine ext4 features")
    return b"shared_blocks" in lines[0].split()


def unshare_copy(work):
    # AOSP e2fsck can return 0 with shared_blocks still set when there
    # were no duplicate blocks. Never clear the feature bit by hand.
    tool = shutil.which("e2fsck")
    require(tool is not None, "missing e2fsck")
    host = Path("/usr/sbin/e2fsck")
    for checker in (tool, host):
        result = subprocess.run([checker, "-fy", "-E", "unshare_blocks", work],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        require(result.returncode in (0, 1), "failed to unshare ext4 blocks")
        if not shared(work):
            return
        if not os.access(host, os.X_OK) or host.samefile(tool):
            break
    raise ValueError("shared ext4 blocks remain")


EGL = "/system/vendor/lib/egl/libEGL_mid4x10.so"


def software_guest(work):
    from audit_image import Ext4

    fs = Ext4(work)
    for apex in ("gatekeeper.nonsecure", "keymint.rust_nonsecure"):
        fs.regular("/system/vendor/apex/com.android.hardware." + apex + ".apex")
    return fs


WIDGETS = "/system/vendor/etc/permissions/android.software.app_widgets.xml"


def add_widgets(work, tmp, aosp):
    """Bring an older software HAL image in line with both product definitions."""
    fs = software_guest(work)
    require(not fs.read("stat", WIDGETS), "existing widget declaration")
    source = aosp / "frameworks/native/data/etc/android.software.app_widgets.xml"
    data = source.read_bytes()
    require(hashlib.sha256(data).hexdigest() ==
            "69aed08347767f009fe5aef9ed239ad91000e5ed56f7bd06d0e83391eb7d7578",
            "unexpected Android 17 widget declaration")
    label = b"u:object_r:vendor_configs_file:s0\0"
    (tmp / "widgets.xml").write_bytes(data)
    (tmp / "widget-label").write_bytes(label)
    commands = (f"write widgets.xml {WIDGETS}\nsif {WIDGETS} mode 0100644\n"
                f"ea_set -f widget-label {WIDGETS} security.selinux\n")
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=tmp,
                            input=commands, capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:], "debugfs failed to add widget declaration")
    require(re.search(rb"regular\s+Mode:\s+0644\b", fs.read("stat", WIDGETS))
            and fs.label(WIDGETS) == label and fs.contents(WIDGETS) == data,
            "widget declaration readback failed")


CODEC_PATH = "/system/etc/mid4x10-codec.bin"
WAKE_PATH = "/system/etc/mid4x10-vm-wake.sh"
WAKE_SERVICE = b"""
service vm-wake /system/bin/sh /system/etc/mid4x10-vm-wake.sh
    user shell
    group shell log readproc input
    seclabel u:r:shell:s0
    disabled
    oneshot

on property:sys.boot_completed=1
    start vm-wake
"""


def wake_script(*, repeat=False, gesture=False, animator_scale=None):
    require(animator_scale is None or gesture, "animator scale needs --vm-gesture")
    require(animator_scale in (None, "0.0", "1.0"), "invalid animator scale")
    require(not gesture or repeat, "gesture needs --vm-repeat")
    from ram.secure_guest import BOOT_LOCK, EARLY_HOME, REPEAT_LOCK
    # Non-quiet grep consumes the complete dump even after a match.
    home = EARLY_HOME.replace(b"grep -qx ", b"grep -x >/dev/null ") if repeat else EARLY_HOME
    # EARLY_HOME requires user 0 with no credential before requesting dismissal.
    first = (b"exec >/data/local/tmp/wake.txt 2>&1 || exit 1\necho waiting\n"
            b"logcat -b system -b main -v brief -m 1 -e 'Finished processing BOOT_COMPLETED for u0' "
            b"-s UserController:I '*:S' | grep -E '^I/UserController *\\( *[0-9]+\\): "
            b"Finished processing BOOT_COMPLETED for u0$' || exit 1\n"
            + home + b"\nsleep 90\ndumpsys -t 90 window -a >/data/local/tmp/windows.txt && echo done\n")
    if not repeat:
        return first
    # The boot OFF -> LOCKSCREEN entry remains in logcat during the
    # second wake. Only use the latest completed transition for this gate.
    second = home.replace(BOOT_LOCK, REPEAT_LOCK)
    require(second != home, "missing lock screen readiness check")
    script = first + (
        b'[ "$ready" = 0 ] && grep -qE "^  mCurrentFocus=Window.* u0 com[.]android[.]launcher3/" /data/local/tmp/windows.txt || exit 1\n'
        b'exec >/data/local/tmp/repeat.txt 2>&1 || exit 1\n'
        b'echo sleeping\ninput keyevent SLEEP || exit 1\n'
        b'for i in 1 2 3 4 5 6; do sleep 5; '
        # Drain dumpsys before checking the state. grep -q can close the
        # pipe early and leave a truncated display report.
        b'display=$({ dumpsys -t 25 display 2>&1 && echo ok; } | '
        b'grep -E "^  mScreenState=|^ok$|DUMP TIMEOUT|Permission Denial|Permission denied"); '
        b'[ "$display" = "$(printf "  mScreenState=OFF\\nok")" ] && { echo asleep; break; }; '
        b'[ "$i" != 6 ] || exit 1; done\n'
        + second
        + b'\n[ "$ready" = 0 ] || exit 1\nsleep 90\n'
        b'dumpsys -t 90 window -a >/data/local/tmp/repeat-windows.txt && echo done\n'
    )
    if animator_scale is not None:
        script += (b"settings put global animator_duration_scale " + animator_scale.encode() + b" || exit 1\n"
                   b"settings get global animator_duration_scale >/data/local/tmp/scale.txt || exit 1\n"
                   b"sleep 10\n")
    if gesture:
        script += (Path(__file__).parent / "ram/launcher_gesture.sh").read_bytes()
    return script


RE_SCHED = b"debug.sf.disable_sched_fifo_re"
SF_SCHED = b"debug.sf.disable_sched_fifo_sf"


def ordinary_render_thread(work, tmp, *, timed=False):
    """Keep RenderEngine out of SCHED_FIFO in a single-CPU software-rendered VM."""
    if timed:
        from audit_image import Ext4
        fs = Ext4(work)
        library = fs.contents("/system/lib/libandroid_runtime.so", limit=32 << 20)
        require(b"AssetManagerTime\0" in library and b"runqueue_us=%lld margin_us=%lld" in library,
                "expected VM AssetManager scheduler instrumentation")
    else:
        fs = software_guest(work)
    path = "/system/build.prop"
    data = fs.contents(path)
    require(re.findall(rb"^ro\.build\.type=(.*)$", data, re.M) == [b"userdebug"],
            "RenderEngine scheduling test requires userdebug")
    require(RE_SCHED not in data, "existing RenderEngine scheduling property")
    append_property(work, tmp, fs, path, data, RE_SCHED + b"=true")


def pulse_properties(work, *, skipped=False, check_fifo=False, check_queue=False, check_blast=False):
    """Check the VM clip and all property files before staging or replay."""
    from audit_image import Ext4, PROP_ROOTS
    from check_audio_boot import low_rate_clip

    fs = Ext4(work)
    path = "/system/build.prop"
    data = fs.contents(path)
    for key, expected in ((b"ro.build.type", b"userdebug"), (b"ro.product.system.device", b"mid4x10"),
                          (b"ro.hw_timeout_multiplier", b"50"), (b"service.sf.prime_shader_cache", b"0")):
        require(re.findall(rb"^" + re.escape(key) + rb"=(.*)$", data, re.M) == [expected],
                "expected MID4X10 userdebug VM properties")
    require(fs.contents("/system/media/bootanimation.zip") == low_rate_clip(),
            "expected original VM pulse animation")
    overrides = []
    low_ram = []
    for root in PROP_ROOTS:
        for suffix in ("/build.prop", "/etc/build.prop"):
            props = root + suffix
            if props == path or fs.read("stat", props):
                content = data if props == path else fs.contents(props)
                for line in content.splitlines():
                    key, sep, _ = line.partition(b"=")
                    key = key.strip().rstrip(b"?").strip()
                    if check_queue and sep and not key.startswith(b"#"):
                        require(not key.endswith(BROADCAST_KEY),
                                "existing broadcast queue setting")
                        if key == b"ro.config.low_ram":
                            low_ram.append(line)
                    if check_blast and sep:
                        require(key != BLAST_KEY, "existing transition sync setting")
                    if check_fifo and sep:
                        require(not key.startswith(b"debug.sf.disable_sched_fifo_"),
                                "existing graphics scheduling setting")
                    if sep and key in (
                            b"debug.sf.nobootanimation", b"debug.sf.boot_animation"):
                        overrides.append((props, line))
    if check_queue:
        require(low_ram == [b"ro.config.low_ram=true"], "expected one low RAM declaration")
    if skipped:
        require(overrides == [(path, b"debug.sf.nobootanimation=1")],
                "expected one VM boot animation override")
    else:
        require(not overrides, "existing boot animation setting")
    return fs, path, data


BLAST_KEY = b"persist.wm.debug.shell_transit_blast"


def blast_transitions(work, tmp):
    """Use Android's synchronized window buffers in a fresh no-pulse VM."""
    fs, path, data = pulse_properties(work, skipped=True, check_blast=True)
    append_property(work, tmp, fs, path, data, BLAST_KEY + b"=true")


BROADCAST_KEY = b"activity_manager_native_boot.bcast_max_running_process_queues"
SINGLE_QUEUE = b"persist.sys." + BROADCAST_KEY + b"=1"


def single_broadcast_queue(props):
    require(BROADCAST_KEY not in props, "existing broadcast queue setting")
    return props + b"\n" + SINGLE_QUEUE + b"\n"


def ordinary_broadcast_queue(work, tmp):
    """Reuse the SD guest override on an existing no-pulse desktop copy."""
    fs, path, data = pulse_properties(work, skipped=True, check_queue=True)
    updated = single_broadcast_queue(data)
    append_property(work, tmp, fs, path, data, SINGLE_QUEUE)
    require(fs.contents(path) == updated, "unexpected broadcast override readback")


def ordinary_surfaceflinger(work, tmp):
    """Change only the main SurfaceFlinger thread policy in the no-pulse VM."""
    fs, path, data = pulse_properties(work, skipped=True, check_fifo=True)
    require(SF_SCHED + b"\0" in fs.contents("/system/bin/surfaceflinger", limit=32 << 20),
            "missing SurfaceFlinger scheduling flag")
    append_property(work, tmp, fs, path, data, SF_SCHED + b"=true")


def skip_pulse(work, tmp):
    """Suppress SurfaceFlinger's animation start in an existing VM pulse image."""
    fs, path, data = pulse_properties(work)
    append_property(work, tmp, fs, path, data, b"debug.sf.nobootanimation=1")


def append_property(work, tmp, fs, path, data, setting):
    label = fs.label(path)
    mode = rb"regular\s+Mode:\s+(0600|0644)\b"
    original = re.search(mode, fs.read("stat", path))
    require(label and original, "unexpected build.prop metadata")
    permissions = original[1].decode()
    updated = data + b"\n" + setting + b"\n"
    (tmp / "props").write_bytes(updated)
    (tmp / "prop-label").write_bytes(label)
    commands = (f"rm {path}\nwrite props {path}\nsif {path} mode 010{permissions}\n"
                f"ea_set -f prop-label {path} security.selinux\n")
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=tmp,
                            input=commands, capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:] and fs.contents(path) == updated
            and fs.label(path) == label and re.findall(mode, fs.read("stat", path)) == [original[1]],
            "VM build.prop readback failed")


def codec_script(*, surface=False, chain=False):
    require(not (surface and chain), "choose one codec output mode")
    script = (Path(__file__).parent / "ram/install_codec.sh").read_bytes()
    if surface or chain:
        launch = b'cmd activity start --user 0 -n "$pkg/.Probe"'
        require(script.count(launch) == 1, "unexpected codec launch command")
        if chain:
            return script.replace(launch, launch + b' -a "$pkg.CHAIN"')
        script = script.replace(launch, b"log -t VMcheck 'starting surface probe on AIDL' || exit 1\n"
                                + launch + b' -a "$pkg.SURFACE"')
    return script


def add_vm_logcat(work, tmp, *, wake=False, repeat=False, gesture=False, animator_scale=None,
                  codec=None, codec_surface=False, codec_chain=False):
    """Capture boot evidence inside a disposable userdebug guest's data overlay."""
    require(codec is None or (wake and not repeat), "codec installation requires a single --vm-wake")
    fs = software_guest(work)
    require(re.findall(rb"^ro\.build\.type=(.*)$", fs.contents("/system/build.prop"), re.M)
            == [b"userdebug"], "VM logcat requires userdebug")
    fs.regular("/system/bin/logcatd", executable=True)
    path = "/system/etc/init/hw/init.rc"
    rc = fs.contents(path)
    label = fs.label(path)
    mode = rb"regular\s+Mode:\s+0644\b"
    require(label and re.search(mode, fs.read("stat", path)), "unexpected VM init metadata")
    anchor = b"    exec - system system -- /system/bin/vdc keymaster earlyBootEnded"
    require(rc.splitlines().count(anchor) == 1 and rc.count(anchor) == 1, "unexpected VM init trigger")
    require(not re.search(rb"^\s*start\s+logcatd\b", rc, re.M), "existing logcatd start")
    updated = rc.replace(anchor, b"    mkdir /data/misc/logd 0750 logd log\n    start logcatd\n" + anchor)
    if wake:
        require(b"vm-wake" not in rc and not fs.read("stat", WAKE_PATH), "existing VM wake service")
        updated += WAKE_SERVICE
        script = wake_script(repeat=repeat, gesture=gesture, animator_scale=animator_scale)
        if codec is not None:
            from android import build_codec_probe as probe
            from audit_image import CODEC2_AIDL, codec2_properties
            # Earlier VM builds default to HIDL and cannot discover the software decoder.
            if not codec2_properties(fs):
                vendor, setting = CODEC2_AIDL
                append_property(work, tmp, fs, vendor, fs.contents(vendor), setting)
            require(codec2_properties(fs) == [CODEC2_AIDL], "conflicting Codec2 selection")
            require(not fs.read("stat", CODEC_PATH), "existing codec fixture")
            probe.build(*codec, tmp / "apk", chain=codec_chain)
            script += codec_script(surface=codec_surface, chain=codec_chain)
        (tmp / "wake.sh").write_bytes(script)
    (tmp / "init.rc").write_bytes(updated)
    (tmp / "init-label").write_bytes(label)
    commands = (f"rm {path}\nwrite init.rc {path}\nsif {path} mode 0100644\n"
                f"ea_set -f init-label {path} security.selinux\n")
    if wake:
        commands += (f"write wake.sh {WAKE_PATH}\nsif {WAKE_PATH} mode 0100644\n"
                     f"ea_set {WAKE_PATH} security.selinux u:object_r:system_file:s0\n")
    if codec is not None:
        commands += (f"write apk/{probe.APK} {CODEC_PATH}\nsif {CODEC_PATH} mode 0100644\n"
                     f"ea_set {CODEC_PATH} security.selinux u:object_r:system_file:s0\n")
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=tmp,
                            input=commands, capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:], "debugfs failed to enable VM logcat")
    if codec is not None:
        require(re.search(mode, fs.read("stat", CODEC_PATH))
                and fs.label(CODEC_PATH).rstrip(b"\0") == b"u:object_r:system_file:s0"
                and fs.contents(CODEC_PATH) == (tmp / "apk" / probe.APK).read_bytes(),
                "codec fixture readback failed")
    if wake:
        require(re.search(mode, fs.read("stat", WAKE_PATH))
                and fs.label(WAKE_PATH).rstrip(b"\0") == b"u:object_r:system_file:s0"
                and fs.contents(WAKE_PATH) == script, "VM wake script readback failed")
    require(re.search(mode, fs.read("stat", path)) and fs.label(path) == label
            and fs.contents(path) == updated, "VM init readback failed")


def probe_guest(work):
    from audit_image import Ext4

    # The OP-TEE guest uses the tablet product, without software_guest's HALs.
    fs = Ext4(work)
    props = fs.contents("/system/build.prop").splitlines()
    vendor = fs.contents("/system/vendor/build.prop").splitlines()
    require(b"ro.build.type=userdebug" in props and b"ro.build.version.sdk=37" in props
            and b"ro.product.vendor.device=mid4x10" in vendor, "expected MID4X10 API 37 userdebug")
    return fs


def write_probe(work, tmp, fs, files):
    commands = "".join(f"write {src} {path}\nsif {path} mode 0100644\n"
                       f"ea_set {path} security.selinux u:object_r:system_file:s0\n"
                       for src, path in files.items())
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=tmp,
                            input=commands, capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:], "debugfs failed to stage VM probe")
    for src, path in files.items():
        require(re.search(rb"regular\s+Mode:\s+0644\b", fs.read("stat", path))
                and fs.label(path).rstrip(b"\0") == b"u:object_r:system_file:s0"
                and fs.contents(path) == (tmp / src).read_bytes(), "VM probe readback failed")


def skip_16k_receiver(work, tmp):
    fs = probe_guest(work)
    vendor = fs.contents("/system/vendor/build.prop").splitlines()
    for key, value in ((b"ro.product.build.16k_page.enabled", b"false"),
                       (b"ro.vendor.product.cpu.abilist", b"armeabi-v7a,armeabi")):
        require([line for line in vendor if line.startswith(key + b"=")] == [key + b"=" + value],
                "expected ARMv7 vendor with 16 KiB developer option disabled")
    receiver_override(work, tmp, fs, "skip-16k-receiver.xml", "Settings")


def skip_dsu_notification(work, tmp):
    """Only for the fixed-partition DW snapshot with fresh data and no GSI."""
    fs = probe_guest(work)
    vendor = fs.contents("/system/vendor/build.prop").splitlines()
    require([line for line in vendor if line.startswith(b"ro.vendor.product.cpu.abilist=")]
            == [b"ro.vendor.product.cpu.abilist=armeabi-v7a,armeabi"], "expected ARMv7 vendor")
    for path in ("/system/build.prop", "/system/vendor/build.prop",
                 "/system/product/build.prop", "/system/system_ext/build.prop"):
        if fs.read("stat", path):
            require(not re.search(rb"(?m)^\s*(?:ro\.boot\.dynamic_partitions|ro\.gsid\.image_running|"
                                  rb"gsid\.image_installed|ro\.virtual_ab\.enabled)\s*=(?!false$|0$)",
                                  fs.contents(path)), "unexpected dynamic system configuration")
    apk = "/system/priv-app/DynamicSystemInstallationService/DynamicSystemInstallationService.apk"
    require(b"Type: regular" in fs.read("stat", apk), "missing Dynamic System APK")
    receiver_override(work, tmp, fs, "skip-dsu-notification.xml", "Dynamic System")


def receiver_override(work, tmp, fs, name, package):
    source = Path(__file__).resolve().parent / "ram" / name
    target = "/system/etc/sysconfig/" + source.name
    require(not fs.read("stat", target), f"existing {package} receiver override")
    (tmp / source.name).write_bytes(source.read_bytes())
    write_probe(work, tmp, fs, {source.name: target})


def add_public_probe(work, tmp):
    fs = probe_guest(work)
    path = "/system/etc/public_probe.bin"
    require(not fs.read("stat", path), "existing virtual SD probe")
    source = Path(__file__).resolve().parent / "ram" / "public_probe.sh"
    (tmp / source.name).write_bytes(source.read_bytes())
    write_probe(work, tmp, fs, {source.name: path})


def add_split_probe(work, tmp, roots):
    """Stage inert fixtures for explicit installation in a disposable QEMU snapshot."""
    from android import build_split_probe
    fs = probe_guest(work)
    files = {"split/MidSplitBase.apk": "/system/etc/MidSplitBase.bin",
             "split/MidSplitArm.apk": "/system/etc/MidSplitArm.bin",
             "install_split.sh": "/system/etc/install_split.bin"}
    for path in files.values():
        require(not fs.read("stat", path), "existing split fixture")
    build_split_probe.build(*roots, tmp / "split")
    (tmp / "install_split.sh").write_bytes((build_split_probe.SOURCE.parent / "install_split.sh").read_bytes())
    write_probe(work, tmp, fs, files)


def add_media_quota(work, tmp, roots):
    """Stage the quota query and independent FUSE removal test on a disposable image."""
    fs = probe_guest(work)
    files = {"quota/media-quota.jar": "/system/etc/media-quota.jar",
             "media_quota.sh": "/system/etc/media_quota.bin",
             "media_rmdir.sh": "/system/etc/media_rmdir.bin"}
    for path in files.values():
        require(not fs.read("stat", path), "existing media quota probe")
    ram = Path(__file__).resolve().parent / "ram"
    subprocess.run(["bash", ram / "build-media-quota.sh", *roots, tmp / "quota"], check=True)
    for driver in ("media_quota.sh", "media_rmdir.sh"):
        (tmp / driver).write_bytes((ram / driver).read_bytes())
    write_probe(work, tmp, fs, files)


def add_camera_probe(work, tmp, roots, allocator=None):
    """Add the guest provider and stage a regular APK for later shell installation."""
    from ram.system_disk import CAMERA_SERVICE

    provider, apk = roots
    fs = probe_guest(work)
    vendor = "/system/vendor/"
    ram = Path(__file__).resolve().parent / "ram"
    rules = "etc/ueventd.rc"
    previous = fs.contents(vendor + rules)
    require(b"/dev/video" not in previous, "existing video device rule")
    gralloc = "lib/libminigbm_gralloc.so"
    if allocator is not None:
        from ram.mesa_files import dependencies

        marker = b"QEMU Rockchip render client: guarded PRIME imports"
        require(marker in fs.contents(vendor + gralloc, limit=4 << 20),
                "expected guarded QEMU Rockchip allocator in base image")
        require(allocator.name == Path(gralloc).name and "libdrm.so" in dependencies(allocator),
                "expected ARM minigbm with DRM")
        driver = read_local(allocator, 4 << 20)
        require(marker + b" with camera NV12" in driver, "expected --render-camera allocator")
    service = read_local(provider / CAMERA_SERVICE, 4 << 20)
    require(service.startswith(b"\x7fELF\x01\x01") and service[18:20] == b"\x28\x00"
            and b"/dev/video0\0" in service,
            "expected virtual ARM camera provider")
    files = {
        "bin/hw/" + CAMERA_SERVICE: (service, "hal_camera_default_exec", "0755"),
        "etc/init/camera.rc": ((ram / "camera_registry/camera.rc").read_bytes(), "vendor_configs_file", "0644"),
        "etc/vintf/manifest/camera.xml": ((ram / "camera_registry/camera.xml").read_bytes(),
                                         "vendor_configs_file", "0644"),
        rules: (previous + b"\n/dev/video0 0660 cameraserver camera\n", "vendor_configs_file", "0644"),
    }
    if allocator is not None:
        files[gralloc] = (driver, "same_process_hal_file", "0644")
    commands = []
    for i, (name, (data, context, mode)) in enumerate(files.items()):
        path = vendor + name
        if name in (rules, gralloc):
            commands.append(f"rm {path}")
        else:
            require(not fs.read("stat", path), "existing camera provider file")
        (tmp / f"camera{i}").write_bytes(data)
        (tmp / f"context{i}").write_bytes(f"u:object_r:{context}:s0\0".encode())
        commands.extend([f"write camera{i} {path}", f"sif {path} mode 010{mode}",
                         f"ea_set -f context{i} {path} security.selinux"])
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=tmp,
                            input="\n".join(commands) + "\n", capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:], "failed to stage camera provider")
    for name, (data, context, mode) in files.items():
        path = vendor + name
        require(re.search(rb"regular\s+Mode:\s+" + mode.encode() + rb"\b", fs.read("stat", path))
                and fs.label(path) == f"u:object_r:{context}:s0\0".encode()
                and fs.contents(path, limit=4 << 20) == data, f"camera provider readback failed for {path}")
    for path in ("/system/etc/MidCamera2Probe.bin", "/system/etc/camera2_probe.bin"):
        require(not fs.read("stat", path), "existing camera probe")
    (tmp / "probe.apk").write_bytes(read_local(apk, 1 << 20))
    (tmp / "probe.sh").write_bytes((ram / "camera2_probe.sh").read_bytes())
    probes = {"probe.apk": "/system/etc/MidCamera2Probe.bin",
              "probe.sh": "/system/etc/camera2_probe.bin"}
    # Older VM images lack the early-init export. Without it, loading
    # minigbm in cameraserver can trigger a denied vendor property read.
    rc = ram.parent / "android/mid4x10/mid4x10-vm-minigbm.rc"
    config = "/system/etc/init/" + rc.name
    if not fs.read("stat", config):
        (tmp / rc.name).write_bytes(rc.read_bytes())
        probes[rc.name] = config
    write_probe(work, tmp, fs, probes)


def add_download_probe(work, tmp, roots):
    """Stage an unprivileged MediaStore app for explicit shell installation."""
    from android import build_download_probe

    fs = probe_guest(work)
    files = {"download/MidDownload.apk": "/system/etc/MidDownload.bin",
             "download_probe.sh": "/system/etc/download_probe.bin"}
    for path in files.values():
        require(not fs.read("stat", path), "existing Downloads probe")
    build_download_probe.build(*roots, tmp / "download")
    ram = Path(__file__).resolve().parent / "ram"
    (tmp / "download_probe.sh").write_bytes((ram / "download_probe.sh").read_bytes())
    write_probe(work, tmp, fs, files)


def add_provider_restart(work, tmp):
    fs = probe_guest(work)
    ram = Path(__file__).resolve().parent / "ram"
    path = "/system/etc/provider_restart.bin"
    require(not fs.read("stat", path), "existing provider restart probe")
    require(b"Type: regular" in fs.read("stat", "/system/etc/MidDownload.bin")
            and fs.contents("/system/etc/download_probe.bin") == (ram / "download_probe.sh").read_bytes(),
            "requires matching Downloads probe")
    (tmp / "provider_restart.sh").write_bytes((ram / "provider_restart.sh").read_bytes())
    write_probe(work, tmp, fs, {"provider_restart.sh": path})


def add_picker_probe(work, tmp, roots):
    """Stage an independent reader for a PNG published by the Downloads probe."""
    from android import build_picker_probe

    fs = probe_guest(work)
    for name in ("MidDownload", "download_probe"):
        require(fs.read("stat", f"/system/etc/{name}.bin"), "expected Downloads probe")
    files = {"picker/MidPicker.apk": "/system/etc/MidPicker.bin",
             "picker_probe.sh": "/system/etc/picker_probe.bin"}
    for path in files.values():
        require(not fs.read("stat", path), "existing picker probe")
    build_picker_probe.build(*roots, tmp / "picker")
    ram = Path(__file__).resolve().parent / "ram"
    (tmp / "picker_probe.sh").write_bytes((ram / "picker_probe.sh").read_bytes())
    write_probe(work, tmp, fs, files)


def add_indicator(work, tmp):
    from check_audio_boot import low_rate_clip

    fs = software_guest(work)
    directory = "/system/media"
    path = directory + "/bootanimation.zip"
    require(not fs.read("stat", directory), "existing media directory")
    clip = low_rate_clip()
    (tmp / "clip.zip").write_bytes(clip)
    label = "u:object_r:system_file:s0"
    commands = (f"mkdir {directory}\nsif {directory} mode 040755\n"
                f"ea_set {directory} security.selinux {label}\n"
                f"write clip.zip {path}\nsif {path} mode 0100644\n"
                f"ea_set {path} security.selinux {label}\n")
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=tmp,
                            input=commands, capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:], "debugfs failed to add VM animation")
    for item, mode in ((directory, rb"directory\s+Mode:\s+0755\b"), (path, rb"regular\s+Mode:\s+0644\b")):
        require(re.search(mode, fs.read("stat", item)) and fs.label(item) == label.encode(),
                "unexpected VM animation metadata")
    require(fs.contents(path) == clip, "VM animation readback failed")


def replace_vm_egl(work, tmp, package):
    """Change EGL only on a disposable software HAL guest."""
    from ram.mesa_files import dependencies

    fs = software_guest(work)
    old = fs.contents(EGL, limit=8 << 20)
    require(b"vkms" in old and b"rockchip" not in old, "expected VM VKMS EGL")
    label = fs.label(EGL)
    expected = b"u:object_r:same_process_hal_file:s0"
    require(label in (expected, expected + b"\0"), "unexpected VM EGL label")
    library = package / "egl/libEGL_mid4x10.so"
    dependencies(library)
    require(library.stat().st_size <= 8 << 20, "oversized EGL library")
    data = library.read_bytes()
    require(b"rockchip" in data and b"vkms" not in data, "expected Rockchip EGL")
    (tmp / "egl.so").write_bytes(data)
    (tmp / "label").write_bytes(label)
    commands = (f"rm {EGL}\nwrite egl.so {EGL}\nsif {EGL} mode 0100644\n"
                f"ea_set -f label {EGL} security.selinux\n")
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=tmp,
                            input=commands, capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:], "debugfs failed to replace VM EGL")
    require(fs.contents(EGL, limit=8 << 20) == data and fs.label(EGL) == label,
            "VM EGL readback failed")


SHADOW_LAYOUT_APK = "c4501de5037dfe114279e762dd224a79d919e9a6bf4532cb182dfa1088040ac9"
LAYOUT_APK = "740102b4cf22d290e8bf5b33f653243ab5ed893192c8bd1492af35c5c836c8e3"


def speed_launcher(work, tmp, product):
    stage_launcher(work, tmp, product, layout=None)


def stage_launcher(work, tmp, product, *, layout, shadow=False):
    """Only the speed control uses AOT. Both signed launcher variants use verify."""
    require(not shadow or layout is not None, "shadow comparison needs a launcher APK")
    from android import build_apex_preopt as pre
    from audit_image import Ext4
    from tee_image import launcher_files, rebuild_launcher_art

    product = product.resolve()
    system = product / "system"
    fs = Ext4(work)
    files = dict(launcher_files(fs, priority=shadow))
    wifi = "framework/oat/arm/apex@com.android.wifi@javalib@service-wifi.jar@classes.odex"
    deps = [wifi, *("framework/arm/" + v for v in pre.BOOT),
            *(pre.jar_path(v) for v in pre.WINDOW)]
    for rel in [*deps, *files]:
        require(pre.read_ext4(work, "/system/" + rel) == (system / rel).read_bytes(),
                "different launcher dependency: " + rel)
    base = "system_ext/priv-app/Launcher3QuickStep/"
    if layout is not None:
        apk = read_local(layout, 32 << 20)
        expected = SHADOW_LAYOUT_APK if shadow else LAYOUT_APK
        require(hashlib.sha256(apk).hexdigest() == expected, "unexpected layout launcher APK")
        files[base + "Launcher3QuickStep.apk"] = apk
    rebuild_launcher_art(tmp, product, files, speed=layout is None)
    # The speed comparison preserves the original APK and VDEX inodes.
    replace = list(files) if layout is not None else [base + "oat/arm/Launcher3QuickStep.odex"]
    require(not shared(work), "shared launcher blocks")
    label = b"u:object_r:system_file:s0\0"
    mode = rb"Type: regular\s+Mode:\s+0644\b"
    (tmp / "launcher-label").write_bytes(label)
    commands = []
    for rel in replace:
        path = "/system/" + rel
        require(fs.label(path) == label and re.search(mode, fs.read("stat", path)),
                "unexpected launcher artifact metadata")
        name = Path(rel).name
        (tmp / name).write_bytes(files[rel])
        commands.extend((f"rm {path}", f"write {name} {path}", f"sif {path} mode 0100644",
                         f"ea_set -f launcher-label {path} security.selinux"))
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=tmp,
                            input="\n".join(commands) + "\n", capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:], "launcher staging failed")
    for rel in replace:
        path = "/system/" + rel
        require(fs.label(path) == label and re.search(mode, fs.read("stat", path)),
                "launcher metadata readback failed")
    for rel, data in files.items():
        require(fs.contents("/system/" + rel, limit=128 << 20) == data, "launcher readback mismatch")
    require(pre.read_ext4(work, "/system/" + wifi) == (system / wifi).read_bytes(),
            "Wi-Fi ODEX changed during launcher staging")


def speed_media(work, tmp, out):
    """Compile the installed VM MediaProvider, preserving its APEX and VDEX."""
    from android import build_apex_preopt as pre

    jobs = pre.targets()
    path, = (name for name in jobs if name.endswith("/MediaProvider.apk"))
    apex = "/system/apex/com.android.mediaprovider.apex"
    base = "/system/framework/oat/arm/" + pre.stem(path)
    speed_app(work, tmp, out, path, jobs[path], base, apex=apex)


def speed_settings(work, tmp, out):
    """Compile the installed Settings APK for the ARMv7 userdebug guest."""
    from android import build_apex_preopt as pre

    probe_guest(work)
    root = "/system/system_ext/priv-app/Settings/"
    speed_app(work, tmp, out, root + "Settings.apk", (pre.HTTP, *("/system" + lib for lib in pre.WINDOW)),
              root + "oat/arm/Settings")


def speed_app(work, tmp, out, path, libs, base, *, apex=None):
    """Only replace the ODEX. Require a byte-identical verifier artifact."""
    from android import build_apex_preopt as pre
    from audit_image import Ext4

    out = out.resolve(strict=True)
    system = out / "target/product/mid4x10/system"
    app = Path(path).stem
    for dep in (pre.REF, *("framework/arm/" + v for v in pre.BOOT), *(pre.jar_path(v) for v in libs)):
        require(pre.read_ext4(work, "/system/" + dep) == (system / dep).read_bytes(),
                f"different {app} dependency: " + dep)
    ref = (system / pre.REF).read_bytes()
    container = pre.read_ext4(work, apex or path)
    if apex:
        apk = pre.apks(container, [path])[path]
    else:
        # A staged boot image can have a rebuilt guest ODEX and a stale
        # host ODEX. Validate the installed one against the boot reference
        # and class-loader context below. Only APK and VDEX are reused.
        for location in (path, base + ".vdex"):
            expected = (system / location.removeprefix("/system/")).read_bytes()
            actual = container if location == path else pre.read_ext4(work, location)
            require(actual == expected, "different Settings input: " + location)
        apk = container
    host = pre.context([system / pre.jar_path(v) for v in libs])
    stored = pre.context([f"{v}*{pre.checksum((system / pre.jar_path(v)).read_bytes())}" for v in libs])
    name = Path(base).name
    target = base + ".odex"
    vdex = pre.read_ext4(work, base + ".vdex")
    pre.verify_art(ref, pre.read_ext4(work, target), vdex, path, stored, "verify")
    fs = Ext4(work)
    label = fs.label(target)
    mode = rb"Type: regular\s+Mode:\s+0644\b"
    require(label in (b"u:object_r:system_file:s0", b"u:object_r:system_file:s0\0")
            and re.search(mode, fs.read("stat", target)), f"unexpected {app} ODEX metadata")
    odex = tmp / (name + ".odex")
    with pre.memory_file(apk) as (source, fds):
        cmd = [*pre.flags(out, system, ref, compiler="speed"),
               "--dex-file=" + source, "--dex-location=" + path,
               "--oat-file=" + str(odex), "--class-loader-context=" + host,
               "--stored-class-loader-context=" + pre.context(libs)]
        subprocess.run(cmd, pass_fds=fds, cwd=tmp, capture_output=True, check=True,
                       env={**os.environ, "TMPDIR": str(tmp), "ANDROID_DATA": str(tmp)}, timeout=300 if apex else 1800)
    compiled = odex.read_bytes()
    require(odex.with_suffix(".vdex").read_bytes() == vdex, f"{app} VDEX changed")
    pre.verify_art(ref, compiled, vdex, path, stored, "speed")
    (tmp / "speed-label").write_bytes(label)
    commands = (f"rm {target}\nwrite {odex.name} {target}\nsif {target} mode 0100644\n"
                f"ea_set -f speed-label {target} security.selinux\n")
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=tmp,
                            input=commands, capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:] and fs.label(target) == label
            and re.search(mode, fs.read("stat", target))
            and pre.read_ext4(work, target) == compiled
            and pre.read_ext4(work, base + ".vdex") == vdex
            and pre.read_ext4(work, apex or path) == container, f"{app} staging failed")


def add_preopt(work, tmp, out):
    """Build against this exact image and attach the verified ARM artifacts."""
    from android import build_apex_preopt as pre

    software_guest(work)
    dest = tmp / "preopt"
    pre.generate(out.resolve(strict=True), work, dest)
    files = {}
    commands = []
    for apk in pre.targets():
        for suffix in (".odex", ".vdex"):
            name = pre.stem(apk) + suffix
            require(re.fullmatch(r"[a-zA-Z0-9_@.-]+", name), "unexpected preopt filename")
            path = "/system/framework/oat/arm/" + name
            files[path] = dest / "arm" / name
            commands.extend([f"write {name} {path}", f"sif {path} mode 0100644",
                             f'ea_set {path} security.selinux "u:object_r:system_file:s0\\000"'])
    require(len(files) == 42, "incomplete APEX preopt files")
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=dest / "arm",
                            input="\n".join(commands) + "\n", capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:], "failed to install VM preopt files")
    for path, source in files.items():
        label = subprocess.check_output(["debugfs", "-R", f"ea_get -f /dev/stdout {path} security.selinux",
                                         work], stderr=subprocess.PIPE)
        require(label == b"u:object_r:system_file:s0\0" and pre.read_ext4(work, path) == source.read_bytes(),
                "VM preopt readback failed")


def prepare(source, output, *, lvds_egl=None, low_rate=False, preopt_out=None, widgets=None,
            vm_logcat=False, vm_wake=False, vm_render_other=False, vm_repeat=False, vm_gesture=False,
            vm_animator_scale=None, vm_install_codec=None, vm_codec_memfd=False, vm_codec_surface=False, vm_codec_chain=False,
            vm_timed_render_other=False, vm_skip_pulse=False, vm_launcher_speed=None, vm_sf_other=False,
            vm_layout_launcher=None, vm_shadow_layout_launcher=None, vm_systemui=None,
            vm_web_preopt=None, vm_wakeup_labels=False, vm_split_memfd=None, vm_single_queue=False,
            vm_split_probe=None, vm_media_quota=None, vm_download_probe=None, vm_precompiled_memfd=None,
            vm_avatar_preopt=None, vm_picker_probe=None, vm_camera_probe=None, vm_camera_gralloc=None,
            vm_media_speed=None, vm_public_probe=False, vm_skip_16k_receiver=False, vm_settings_speed=None,
            vm_skip_dsu_notification=False, vm_provider_restart=False, vm_blast=False):
    require(vm_media_speed is None or preopt_out is None, "choose --vm-media-speed or --preopt-out")
    require(vm_camera_gralloc is None or vm_camera_probe is not None,
            "--vm-camera-gralloc requires --vm-camera-probe")
    require(not (vm_codec_memfd and vm_precompiled_memfd is not None),
            "choose one precompiled memfd policy source")
    require(not ((vm_wakeup_labels or vm_split_memfd is not None)
                 and (vm_codec_memfd or vm_precompiled_memfd is not None)),
            "incompatible split and precompiled policies")
    variants = (vm_launcher_speed, vm_layout_launcher, vm_shadow_layout_launcher)
    require(sum(v is not None for v in variants) <= 1, "choose one launcher experiment")
    require(not vm_sf_other or not (vm_render_other or vm_timed_render_other or low_rate or vm_skip_pulse),
            "SurfaceFlinger comparison requires an existing no-pulse VM with default RenderEngine")
    require(not (low_rate and vm_skip_pulse), "skip pulse requires an existing animation")
    require(not (vm_render_other and vm_timed_render_other), "choose one RenderEngine profile")
    require(not (vm_codec_surface and vm_codec_chain), "choose one codec output mode")
    require(not vm_codec_chain or vm_install_codec is not None, "Chain needs --vm-install-codec")
    require(not vm_codec_surface or vm_install_codec is not None, "Surface needs --vm-install-codec")
    require(not vm_codec_memfd or vm_install_codec is not None, "memfd test requires --vm-install-codec")
    require(vm_install_codec is None or (vm_wake and not vm_repeat),
            "codec installation requires a single --vm-wake")
    require(vm_animator_scale is None or vm_gesture, "animator scale needs --vm-gesture")
    require(not vm_gesture or vm_repeat, "gesture needs --vm-repeat")
    require(not vm_repeat or vm_wake, "repeat needs --vm-wake")
    parent = output.parent.resolve(strict=True)
    require(not parent.is_relative_to(Path(__file__).resolve().parents[1]),
            "choose a private output outside this checkout")
    require(not os.path.lexists(output), "output already exists")
    with tempfile.TemporaryDirectory(dir=parent) as directory:
        tmp = Path(directory)
        raw = raw_system(source, tmp)
        work = tmp / "private.raw"
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", raw, work], check=True)
        work.chmod(0o600)
        if shared(work):
            unshare_copy(work)
        require(work.stat().st_size == raw.stat().st_size, "unexpected size change")
        if lvds_egl is not None:
            replace_vm_egl(work, tmp, lvds_egl)
        if widgets is not None:
            add_widgets(work, tmp, widgets)
        if vm_render_other or vm_timed_render_other:
            ordinary_render_thread(work, tmp, timed=vm_timed_render_other)
        if vm_sf_other:
            ordinary_surfaceflinger(work, tmp)
        if vm_launcher_speed is not None:
            speed_launcher(work, tmp, vm_launcher_speed)
        shadow = vm_shadow_layout_launcher is not None
        if shadow or vm_layout_launcher is not None:
            product, layout = vm_shadow_layout_launcher if shadow else vm_layout_launcher
            stage_launcher(work, tmp, product, layout=layout, shadow=shadow)
        if vm_systemui is not None:
            from stage_systemui import stage
            stage(work, tmp, *vm_systemui)
        if vm_avatar_preopt is not None:
            import preopt_avatar
            preopt_avatar.stage(work, tmp, vm_avatar_preopt)
        if vm_web_preopt is not None:
            import preopt_webprobe
            preopt_webprobe.stage(work, tmp, vm_web_preopt)
        if vm_blast:
            blast_transitions(work, tmp)
        if vm_single_queue:
            ordinary_broadcast_queue(work, tmp)
        if vm_skip_pulse:
            skip_pulse(work, tmp)
        if vm_logcat or vm_wake:
            add_vm_logcat(work, tmp, wake=vm_wake, repeat=vm_repeat, gesture=vm_gesture,
                          animator_scale=vm_animator_scale, codec=vm_install_codec,
                          codec_surface=vm_codec_surface, codec_chain=vm_codec_chain)
        if vm_wakeup_labels:
            from vm_codec_policy import prepare_wakeup
            prepare_wakeup(work, tmp)
        if vm_split_memfd is not None:
            from vm_codec_policy import prepare_policy
            prepare_policy(work, tmp, vm_split_memfd, split=True)
        if vm_codec_memfd or vm_precompiled_memfd is not None:
            from vm_codec_policy import prepare_policy
            prepare_policy(work, tmp, vm_install_codec[1] if vm_codec_memfd else vm_precompiled_memfd)
        if low_rate:
            add_indicator(work, tmp)
        if vm_settings_speed is not None:
            speed_settings(work, tmp, vm_settings_speed)
        if vm_media_speed is not None:
            speed_media(work, tmp, vm_media_speed)
        if preopt_out is not None:
            add_preopt(work, tmp, preopt_out)
        if vm_skip_dsu_notification:
            skip_dsu_notification(work, tmp)
        if vm_skip_16k_receiver:
            skip_16k_receiver(work, tmp)
        if vm_public_probe:
            add_public_probe(work, tmp)
        if vm_split_probe is not None:
            add_split_probe(work, tmp, vm_split_probe)
        if vm_media_quota is not None:
            add_media_quota(work, tmp, vm_media_quota)
        if vm_camera_probe is not None:
            add_camera_probe(work, tmp, vm_camera_probe, vm_camera_gralloc)
        if vm_download_probe is not None:
            add_download_probe(work, tmp, vm_download_probe)
        if vm_provider_restart:
            add_provider_restart(work, tmp)
        if vm_picker_probe is not None:
            add_picker_probe(work, tmp, vm_picker_probe)
        subprocess.run(["e2fsck", "-fn", work], check=True, capture_output=True)
        # Same filesystem, atomic publication. Never overwrite another writer.
        os.link(work, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--lvds-egl", type=Path, metavar="MESA_PACKAGE",
                        help="replace only VKMS EGL in a private nonsecure VM with Rockchip EGL")
    parser.add_argument("--low-rate", action="store_true",
                        help="add the silent 192x32 boot indicator to a software HAL VM without /system/media")
    parser.add_argument("--vm-skip-dsu-notification", action="store_true",
                        help="skip DSU notification startup only in a fresh single-system DW snapshot")
    parser.add_argument("--vm-skip-16k-receiver", action="store_true",
                        help="skip Settings 16 KiB notification receiver in a disposable ARMv7 VM")
    parser.add_argument("--vm-provider-restart", action="store_true",
                        help="stage inert MediaProvider restart test for a disposable Downloads guest")
    parser.add_argument("--vm-public-probe", action="store_true",
                        help="stage inert virtual SD test for disposable QEMU snapshots")
    parser.add_argument("--vm-settings-speed", type=Path, metavar="OUT",
                        help="compile Settings ahead of time on an exact ARMv7 VM copy")
    parser.add_argument("--vm-media-speed", type=Path, metavar="OUT",
                        help="compile only the existing VM MediaProvider for Cortex-A7")
    parser.add_argument("--preopt-out", type=Path, metavar="OUT",
                        help="preverify 21 APEX apps using the matching Android build output")
    parser.add_argument("--widgets", type=Path, metavar="AOSP",
                        help="restore the platform app_widgets declaration on an older software VM")
    parser.add_argument("--vm-logcat", action="store_true",
                        help="record boot logs under /data/misc/logd in a disposable userdebug software VM")
    parser.add_argument("--vm-wake", action="store_true",
                        help="include VM logcat and a one-shot shell wake test on a fresh disposable guest")
    parser.add_argument("--vm-camera-gralloc", type=Path,
                        help="replace guarded QEMU gralloc with its --render-camera build")
    parser.add_argument("--vm-camera-probe", nargs=2, type=Path, metavar=("PROVIDER", "APK"),
                        help="stage the virtual CIF HAL and Camera2 app for a disposable ARM VM")
    parser.add_argument("--vm-download-probe", nargs=2, type=Path, metavar=("AOSP", "PRODUCT"),
                        help="stage the scoped Downloads APK in a disposable QEMU image")
    parser.add_argument("--vm-picker-probe", nargs=2, type=Path, metavar=("AOSP", "PRODUCT"),
                        help="stage the independent photo reader alongside the Downloads probe")
    parser.add_argument("--vm-media-quota", nargs=2, type=Path, metavar=("AOSP", "OUT"),
                        help="stage StorageStats and Downloads directory tests in a disposable QEMU image")
    parser.add_argument("--vm-split-probe", nargs=2, type=Path, metavar=("AOSP", "PRODUCT"),
                        help="stage a split APK test for manual launch in a QEMU snapshot only")
    parser.add_argument("--vm-install-codec", nargs=2, type=Path, metavar=("AOSP", "PRODUCT"),
                        help="build a signed AVC test app and install it after the first --vm-wake")
    parser.add_argument("--vm-codec-chain", action="store_true",
                        help="include and launch the 32-picture MediaCodec probe")
    parser.add_argument("--vm-codec-surface", action="store_true",
                        help="use SurfaceView and PixelCopy in the installed AVC probe")
    parser.add_argument("--vm-wakeup-labels", action="store_true",
                        help="add power supply and key wakeup labels to an older split-policy USB desktop")
    parser.add_argument("--vm-split-memfd", type=Path, metavar="PRODUCT",
                        help="enable memfd_class on the split-policy dummy USB desktop VM")
    parser.add_argument("--vm-precompiled-memfd", type=Path, metavar="PRODUCT",
                        help="enable memfd_class on a precompiled userdebug software VM without installing a codec probe")
    parser.add_argument("--vm-codec-memfd", action="store_true",
                        help="rebuild the 202604 userdebug VM policy with memfd_class for --vm-install-codec")
    parser.add_argument("--vm-animator-scale", choices=("0.0", "1.0"),
                        help="set and read back the guest animator scale just before --vm-gesture")
    parser.add_argument("--vm-gesture", action="store_true",
                        help="swipe to All Apps and return after --vm-repeat")
    parser.add_argument("--vm-repeat", action="store_true",
                        help="add explicit sleep and wake after the first focused --vm-wake desktop")
    parser.add_argument("--vm-render-other", action="store_true",
                        help="request SCHED_OTHER for RenderEngine in a software-rendered userdebug VM")
    parser.add_argument("--vm-timed-render-other", action="store_true",
                        help="request SCHED_OTHER only on a userdebug copy with the AssetManager queue probe")
    parser.add_argument("--vm-sf-other", action="store_true",
                        help="request SCHED_OTHER for SurfaceFlinger itself on a VM with pulse already disabled")
    parser.add_argument("--vm-launcher-speed", type=Path, metavar="PRODUCT",
                        help="AOT compile the pinned VM Launcher3 against a matching ARM product")
    parser.add_argument("--vm-layout-launcher", type=Path, nargs=2, metavar=("PRODUCT", "APK"),
                        help="replace Launcher3 with the verified layout XML build and regenerate ARM ART files")
    parser.add_argument("--vm-shadow-layout-launcher", type=Path, nargs=2, metavar=("PRODUCT", "APK"),
                        help="use the verified layout XML build with software fallback for missing icon shadows")
    parser.add_argument("--vm-systemui", type=Path, nargs=3, metavar=("PRODUCT", "APK", "APKSIGNER_JAR"),
                        help="replace SystemUI and regenerate its ARM pair on the priority VM")
    parser.add_argument("--vm-avatar-preopt", type=Path, metavar="PRODUCT",
                        help="correct AvatarPicker ARM loader order on a matching software VM")
    parser.add_argument("--vm-web-preopt", type=Path, metavar="PRODUCT",
                        help="preverify the installed MidWebProbe APK for a private ARM VM")
    parser.add_argument("--vm-skip-pulse", action="store_true",
                        help="suppress boot animation in a userdebug VM copy with an existing pulse clip")
    parser.add_argument("--vm-blast", action="store_true",
                        help="use BLAST transition sync in a fresh no-pulse userdebug VM")
    parser.add_argument("--vm-single-queue", action="store_true",
                        help="limit ordinary broadcasts in an existing low RAM no-pulse userdebug VM")
    args = parser.parse_args()
    prepare(args.source, args.output, lvds_egl=args.lvds_egl, low_rate=args.low_rate,
            vm_settings_speed=args.vm_settings_speed,
            preopt_out=args.preopt_out, vm_media_speed=args.vm_media_speed, widgets=args.widgets, vm_logcat=args.vm_logcat, vm_wake=args.vm_wake,
            vm_render_other=args.vm_render_other, vm_timed_render_other=args.vm_timed_render_other,
            vm_repeat=args.vm_repeat, vm_gesture=args.vm_gesture, vm_skip_pulse=args.vm_skip_pulse,
            vm_single_queue=args.vm_single_queue, vm_blast=args.vm_blast,
            vm_launcher_speed=args.vm_launcher_speed, vm_sf_other=args.vm_sf_other,
            vm_avatar_preopt=args.vm_avatar_preopt,
            vm_systemui=args.vm_systemui, vm_web_preopt=args.vm_web_preopt,
            vm_layout_launcher=args.vm_layout_launcher, vm_shadow_layout_launcher=args.vm_shadow_layout_launcher,
            vm_provider_restart=args.vm_provider_restart,
            vm_skip_dsu_notification=args.vm_skip_dsu_notification,
            vm_skip_16k_receiver=args.vm_skip_16k_receiver, vm_public_probe=args.vm_public_probe,
            vm_camera_probe=args.vm_camera_probe, vm_camera_gralloc=args.vm_camera_gralloc,
            vm_download_probe=args.vm_download_probe, vm_picker_probe=args.vm_picker_probe,
            vm_split_probe=args.vm_split_probe, vm_media_quota=args.vm_media_quota,
            vm_animator_scale=args.vm_animator_scale, vm_install_codec=args.vm_install_codec,
            vm_codec_memfd=args.vm_codec_memfd, vm_codec_surface=args.vm_codec_surface,
            vm_codec_chain=args.vm_codec_chain,
            vm_precompiled_memfd=args.vm_precompiled_memfd,
            vm_wakeup_labels=args.vm_wakeup_labels, vm_split_memfd=args.vm_split_memfd)
    print("Private ext4 VM copy ready. Verify file contents again after edits.")
