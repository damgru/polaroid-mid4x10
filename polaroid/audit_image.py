#!/usr/bin/env python3
"""Read the built Android ext4 image without loop devices or a mounted filesystem."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from android.check_product import BOARD, FSTAB_DEST, INSTALL, POWER_SERVICE, REFERENCE_SERVICES, VM_HAL, install_files
from check_stock import require
from image_boot import raw_system

BASE_BINS = ("init", "bootstrap/linker", "apexd", "app_process32", "servicemanager",
             "surfaceflinger", "vold", "installd", "netd", "audioserver")
BASE_FILES = (
    "etc/init/hw/init.rc", "etc/init/hw/init.zygote32.rc", "etc/selinux/plat_sepolicy.cil",
    "vendor/etc/selinux/precompiled_sepolicy", "lib/bootstrap/libc.so",
    "framework/framework.jar", "framework/services.jar",
    "system_ext/priv-app/SystemUI/SystemUI.apk",
    "system_ext/priv-app/Launcher3QuickStep/Launcher3QuickStep.apk",
)
HAL_BINS = ("android.hardware.sensors-service.mid4x10", "android.hardware.health-service.example",
            "android.hardware.bluetooth-service.default", "wpa_supplicant",
            "android.hardware.graphics.allocator-service.minigbm", "android.hardware.composer.hwc3-service.drm")
DRIVERS = ("libgallium_dri", "egl/libEGL_mid4x10", "egl/libGLESv1_CM_mid4x10",
           "egl/libGLESv2_mid4x10", "hw/gralloc.minigbm", "hw/mapper.minigbm")


class Ext4:
    def __init__(self, path):
        self.path = path.resolve()

    def read(self, command, path, suffix=""):
        # Only internal, fixed Android paths are queried. debugfs reports missing
        # files on stderr but can return success, so validate the result too.
        # ART filenames include @. Android app directories also include ~~ and URL-safe Base64 padding.
        require(re.fullmatch(r"/[a-zA-Z0-9_@./~=-]+", path), "invalid image path")
        return subprocess.check_output(["debugfs", "-R", f"{command} {path}{suffix}", self.path],
                                       stderr=subprocess.PIPE, env=dict(os.environ, LC_ALL="C"))

    def label(self, path):
        return self.read("ea_get -f /dev/stdout", path, " security.selinux")

    def regular(self, path, executable=False):
        info = self.read("stat", path)
        mode = re.search(rb"Type: regular\s+Mode:\s+([0-7]+)", info)
        size = re.search(rb"\bSize:\s+(\d+)", info)
        require(mode and size and int(size[1]), f"missing or empty regular file {path}")
        require(not executable or int(mode[1], 8) & 0o111, f"not executable {path}")
        return int(size[1])

    def contents(self, path, *, limit=2**20):
        length = self.regular(path)
        require(length <= limit, f"unexpected configuration size {path}")
        data = self.read("cat", path)
        require(len(data) == length, f"incomplete read {path}")
        return data

    def link(self, name, target):
        info = self.read("stat", "/" + name)
        require(f'Fast link dest: "{target}"'.encode() in info, f"wrong root link /{name}")

    def apex(self, name):
        base = "/system/apex/com.android." + name
        paths = [base + ext for ext in (".apex", ".capex") if self.read("stat", base + ext)]
        require(len(paths) == 1, f"expected one APEX or CAPEX for {name}")
        self.regular(paths[0])


def audit_policy_inputs(fs):
    """Match the three Android 17 sepolicy_and_mapping genrules on a single-system image."""
    vendor = "/system/vendor/etc/selinux/"
    version = fs.contents(vendor + "plat_sepolicy_vers.txt")
    require(re.fullmatch(rb"[0-9]{6}\n", version), "unexpected Android 17 policy version")
    mapping = "mapping/" + version[:-1].decode("ascii") + ".cil"
    for name in ("plat", "system_ext", "product"):
        directory = "/system/" + ("" if name == "plat" else name + "/") + "etc/selinux/"
        digest = hashlib.sha256()
        for filename in (name + "_sepolicy.cil", mapping):
            digest.update(fs.contents(directory + filename, limit=8 << 20))
        recorded = name + "_sepolicy_and_mapping.sha256"
        expected = digest.hexdigest().encode() + b"\n"
        require(fs.contents(directory + recorded) == expected, f"{name} policy input mismatch")
        require(fs.contents(vendor + "precompiled_sepolicy." + recorded) == expected,
                f"{name} precompiled policy digest mismatch")
    # ODM has no matching digest pair. Catch a damaged one-byte placeholder.
    odm = fs.contents("/system/vendor/odm/etc/selinux/odm_sepolicy.cil")
    require(len(odm) > 1 or odm == b"\n", "invalid ODM policy placeholder")


def audit_fstab(fs, variant=None):
    """Match the late-boot fstab selected by vold for androidboot.hardware=mid4x10."""
    require(variant in (None, "tablet", "vm"), "unknown image variant")
    # /odm/etc links to /vendor/odm/etc on this single-system image. Both
    # ODM and vendor take precedence over /system/etc in GetFstabPath().
    for directory in ("/system/vendor/odm/etc", "/system/vendor/etc"):
        require(not fs.read("stat", directory + "/fstab.mid4x10"), "shadowed /system/etc/fstab.mid4x10")
    actual = fs.contents("/" + FSTAB_DEST)
    variants = ("tablet", "vm") if variant is None else (variant,)
    for name in variants:
        src = install_files(name == "vm")[FSTAB_DEST]
        source = Path(__file__).parent / "android/mid4x10" / src.removeprefix(BOARD + "/")
        if actual == source.read_bytes():
            return
    raise ValueError(f"stale copy /{FSTAB_DEST} for {variant or 'either variant'}")


CODEC2_AIDL = ("/system/vendor/build.prop", b"media.c2.hal.selection=aidl")
PROP_ROOTS = ("/system", "/system/product", "/system/system_ext", "/system/vendor", "/system/vendor/odm")


def codec2_properties(fs):
    selectors = []
    for root in PROP_ROOTS:
        for path in ("/build.prop", "/etc/build.prop"):
            props = root + path
            if not fs.read("stat", props):
                continue
            for line in fs.contents(props).splitlines():
                key, sep, _ = line.partition(b"=")
                if sep and key.strip().rstrip(b"?").strip() == b"media.c2.hal.selection":
                    selectors.append((props, line))
    return selectors


def audit_variant(fs, variant, *, codec2_aidl=False, adb_auth=False):
    """Distinguish our two userdebug products even when built into the same output path."""
    require(variant in ("tablet", "vm"), "unknown image variant")
    vm = variant == "vm"
    hwui = "/system/lib/libhwui.so"
    if not vm and fs.read("stat", hwui):
        library = fs.contents(hwui, limit=32 * 2**20)
        require(b"MidRenderRetire" not in library, "VM RenderProxy retirement in tablet image")
        require(b"MidRenderDelete" not in library,
                "VM RenderProxy timing probe in tablet image")
    runtime = "/system/lib/libandroid_runtime.so"
    if not vm and fs.read("stat", runtime):
        library = fs.contents(runtime, limit=32 * 2**20)
        require(b"MID4X10-quota-dir" not in library, "VM project ID probe in tablet image")
        for probe in ("ApkAssets", "AssetManager"):
            require((probe + "Time").encode() not in library, f"VM {probe} timing probe in tablet image")
    expected = {f"/system/vendor/apex/{name}.apex" for name in VM_HAL} if vm else set()
    found = set()
    timeouts = []
    priming = []
    adb = []
    for root in PROP_ROOTS:
        for path in ("/build.prop", "/etc/build.prop"):
            props = root + path
            if props != "/system/build.prop" and not fs.read("stat", props):
                continue
            for line in fs.contents(props).splitlines():
                key, sep, value = line.partition(b"=")
                if sep and key.strip().rstrip(b"?").strip() == b"ro.adb.secure":
                    adb.append((props, line))
                if sep and key.strip() == b"ro.hw_timeout_multiplier":
                    timeouts.append((props, value.strip()))
                if sep and key.strip() == b"service.sf.prime_shader_cache":
                    priming.append((props, value.strip()))
        for name in sorted(REFERENCE_SERVICES):
            require(not fs.read("stat", root + "/bin/hw/" + name),
                    "unexpected standalone reference security service")
        directory = root + "/apex"
        entries = fs.read("ls -p", directory)
        if not entries:
            require(root not in ("/system", "/system/vendor") and not fs.read("stat", directory),
                    f"cannot read {directory}")
        for line in entries.decode().splitlines():
            if not line:
                continue
            fields = line.split("/")
            require(len(fields) >= 7, f"invalid listing for {directory}")
            if any(fields[5].startswith(name) for name in VM_HAL):
                path = directory + "/" + fields[5]
                fs.regular(path)
                found.add(path)
    require(found == expected, f"unexpected VM reference HALs for {variant}")
    require(timeouts == ([("/system/build.prop", b"50")] if vm else []), f"unexpected timeout setting for {variant}")
    require(priming == ([("/system/build.prop", b"0")] if vm else []),
            f"unexpected shader cache setting for {variant}")
    if adb_auth:
        require(adb == [("/system/build.prop", b"ro.adb.secure=1")],
                "expected one ro.adb.secure=1 in system/build.prop")
        print("ADB host authentication requested in system properties")
    if codec2_aidl:
        require(codec2_properties(fs) == [CODEC2_AIDL],
                "expected one AIDL Codec2 selection in vendor/build.prop")
        print("Codec2 client configured for AIDL")
    audit_fstab(fs, variant)
    # Older VM images predate this optional debug default.
    config = "/system/etc/init/mid4x10-vm-minigbm.rc"
    if fs.read("stat", config):
        require(vm, "VM minigbm configuration in tablet image")
        lines = [line.strip() for line in fs.contents(config).splitlines()
                 if line.strip() and not line.lstrip().startswith(b"#")]
        require(lines == [b"on early-init", b"export vendor.minigbm.debug 0"],
                "unexpected VM minigbm configuration")
    if vm:
        rules = fs.contents("/system/vendor/etc/selinux/vendor_sepolicy.cil").splitlines()
        for suffix in ("wakeup", "rtc/rtc0/alarmtimer.0.auto/wakeup"):
            path = "/devices/platform/9010000.pl031/" + suffix
            label = f'(genfscon sysfs "{path}" (u object_r sysfs_wakeup ((s0) (s0))))'
            require(label.encode() in rules, f"missing VM wakeup label for {path}")
    print(f"Reference HAL inventory, fstab and timeout settings match {variant}")


def audit_apex_storage(fs):
    props = fs.contents("/system/build.prop").splitlines()
    values = [line.partition(b"=")[2] for line in props if line.startswith(b"apexd.config.compressed_apex=")]
    require(values == [b"false"], "expected a single disabled compressed APEX property")
    for root in ("", "/product", "/system_ext", "/vendor", "/vendor/odm"):
        directory = "/system" + root + "/apex"
        entries = fs.read("ls -p", directory)
        if not entries:
            require(root and not fs.read("stat", directory), f"cannot read {directory}")
            continue
        require(b".capex/" not in entries, f"compressed APEX under {directory}")
    print("Preinstalled APEX directories contain no CAPEX files")


def audit_device_contexts(fs):
    contexts = fs.contents("/system/vendor/etc/selinux/vendor_file_contexts")
    rules = [line.split() for line in contexts.splitlines()]
    for path, label in ((b"/dev/block/zram0", b"swap_block_device"),
                        (b"/dev/dri", b"gpu_device"),
                        (b"/dev/dri/card0", b"graphics_device"),
                        (b"/dev/dri/card1", b"graphics_device"),
                        (b"/dev/dri/renderD128", b"gpu_device")):
        matches = [rule for rule in rules if rule and rule[0] == path]
        require(matches == [[path, b"u:object_r:" + label + b":s0"]],
                f"missing or conflicting {path.decode().split('/')[-1]} label")


def audit_mapper_context(fs):
    contexts = fs.contents("/system/vendor/etc/selinux/vendor_service_contexts")
    rules = [line.partition(b"#")[0].split() for line in contexts.splitlines()]
    mapper = [rule for rule in rules if rule and rule[0] == b"mapper/minigbm"]
    require(mapper == [[b"mapper/minigbm", b"u:object_r:hal_graphics_mapper_service:s0"]],
            "missing or conflicting mapper/minigbm service label")


def audit_power(fs):
    """Check the standalone IPower service required by Android 17 HintManager."""
    binary = "/system/vendor/bin/hw/" + POWER_SERVICE
    fs.regular(binary, executable=True)
    require(fs.label(binary) == b"u:object_r:hal_power_default_exec:s0\0", "wrong Power HAL executable label")
    fs.regular("/system/vendor/lib/android.hardware.power-V7-ndk.so")

    rc = fs.contents("/system/vendor/etc/init/power-default.rc")
    lines = [line.split() for line in rc.splitlines() if line.strip() and not line.lstrip().startswith(b"#")]
    require(lines == [[b"service", b"vendor.power-default", b"/vendor/bin/hw/" + POWER_SERVICE.encode()],
                      [b"class", b"hal"], [b"user", b"nobody"], [b"group", b"system"]],
            "unexpected Power HAL init service")

    audit_service_manifest(fs, "power-default.xml", "android.hardware.power", "7", "IPower/default")


def audit_power_queue(fs):
    rules = set(fs.contents("/system/vendor/etc/selinux/vendor_sepolicy.cil").splitlines())
    expected = {
        b"(type hal_power_default_tmpfs)",
        b"(typetransition hal_power_default tmpfs_202604 file hal_power_default_tmpfs)",
        b"(allow hal_power_default hal_power_default_tmpfs (file (read write getattr map)))",
        b"(allow system_server_202604 hal_power_default_tmpfs (file (read write)))",
    }
    require(expected <= rules, "missing IPower queue policy in vendor CIL")


def audit_service_manifest(fs, filename, name, version, instance):
    try:
        root = ET.fromstring(fs.contents("/system/vendor/etc/vintf/manifest/" + filename))
    except ET.ParseError as error:
        raise ValueError(f"invalid {name} VINTF XML") from error
    hals = root.findall("hal")
    require(root.tag == "manifest" and root.get("type") == "device" and len(hals) == 1
            and hals[0].get("format") == "aidl"
            and [n.text for n in hals[0].findall("name")] == [name]
            and [v.text for v in hals[0].findall("version")] == [version]
            and [f.text for f in hals[0].findall("fqname")] == [instance],
            f"expected AIDL V{version} {instance} in vendor manifest fragment")


def audit_supplicant(fs):
    binary = "/system/vendor/bin/hw/wpa_supplicant"
    require(fs.label(binary) == b"u:object_r:hal_wifi_supplicant_default_exec:s0\0",
            "wrong Wi-Fi supplicant executable label")
    audit_service_manifest(fs, "android.hardware.wifi.supplicant.xml",
                           "android.hardware.wifi.supplicant", "5", "ISupplicant/default")
    for library in ("android.hardware.wifi.supplicant-V5-ndk", "android.system.keystore2-V1-ndk",
                    "libkeystore-engine-wifi-hidl", "libnl", "libssl", "libcrypto"):
        fs.regular("/system/vendor/lib/" + library + ".so")


def audit_odm(fs):
    contexts = Path(__file__).parent / "android/mid4x10/sepolicy/vendor/file_contexts"
    labels = {}
    for line in contexts.read_text().splitlines():
        if line.startswith("/system/vendor/odm/etc/selinux/odm_"):
            path, label = line.split()
            labels[path.replace(r"\.", ".")] = label.encode() + b"\0"
    require(len(labels) == 7, "unexpected ODM policy inventory")
    # Bionic reads both files through /odm/etc even when the generated files are empty.
    for name in ("passwd", "group"):
        labels["/system/vendor/odm/etc/" + name] = b"u:object_r:vendor_configs_file:s0\0"
    for path, expected in labels.items():
        actual = fs.label(path)
        require(actual == expected, f"wrong SELinux label on {path}")


def audit(fs, aosp=None):
    fs.link("init", "/system/bin/init")
    for name in ("vendor", "product", "system_ext"):
        fs.link(name, "/system/" + name)
    for name in BASE_BINS:
        fs.regular("/system/bin/" + name, executable=True)
    for name in BASE_FILES:
        fs.regular("/system/" + name)
    for name in ("runtime", "art", "i18n", "tzdata", "wifi", "bt", "tethering", "media", "media.swcodec"):
        fs.apex(name)
    print("Found ARM32 bootstrap, framework, Launcher3, SystemUI and core APEX files")
    if aosp is None:
        return
    root = ET.fromstring(fs.contents("/system/vendor/etc/vintf/manifest.xml"))
    require(root.tag == "manifest" and root.get("type") == "device" and root.get("target-level") == "202604"
            and root.findtext("sepolicy/version") == "202604", "wrong vendor manifest or policy level")
    audit_odm(fs)
    audit_device_contexts(fs)
    audit_mapper_context(fs)
    require(b"Type: directory" in fs.read("stat", "/metadata"), "missing /metadata mount point")
    require(fs.label("/metadata") == b"u:object_r:metadata_file:s0\0", "wrong /metadata label")
    audit_fstab(fs)
    for dest, src in INSTALL.items():
        if dest == FSTAB_DEST:
            continue
        source = aosp / src
        if src.startswith(BOARD + "/"):
            source = Path(__file__).parent / "android/mid4x10" / src.removeprefix(BOARD + "/")
        require(fs.contents("/" + dest) == source.read_bytes(), f"stale copy /{dest}")
    for name in HAL_BINS:
        fs.regular("/system/vendor/bin/hw/" + name, executable=True)
    for name in DRIVERS:
        fs.regular("/system/vendor/lib/" + name + ".so")
    fs.regular("/system/vendor/apex/com.android.hardware.audio.apex")
    audit_power(fs)
    audit_supplicant(fs)
    print(f"Checked vendor manifest, {len(INSTALL)} board copies, HAL binaries, audio and graphics libraries")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--aosp", type=Path, help="also check Polaroid files against the staged AOSP checkout")
    parser.add_argument("--uncompressed", action="store_true", help="reject CAPEX and stale compression settings")
    parser.add_argument("--variant", choices=("tablet", "vm"), help="check reference HAL, fstab and timeout isolation")
    parser.add_argument("--usb-framework", type=Path, metavar="DEXDUMP",
                        help="check the UDC startup patch and labels with --variant and SDK dexdump")
    parser.add_argument("--adb-auth", action="store_true", help="require ADB host authorization in build properties")
    parser.add_argument("--codec2-aidl", action="store_true", help="require the AIDL Codec2 client with --variant")
    parser.add_argument("--policy-inputs", action="store_true",
                        help="check the three Android 17 split policy digest pairs against their inputs")
    parser.add_argument("--power-queue", action="store_true", help="check the IPower FMQ policy in vendor CIL")
    parser.add_argument("--boringssl-init", action="store_true", help="check packaged ARM32 self-test imports")
    args = parser.parse_args()
    if args.usb_framework and not args.variant:
        parser.error("--usb-framework needs --variant")
    if args.adb_auth and not args.variant:
        parser.error("--adb-auth needs --variant")
    if args.codec2_aidl and not args.variant:
        parser.error("--codec2-aidl needs --variant")
    with tempfile.TemporaryDirectory() as work:
        fs = Ext4(raw_system(args.image, Path(work)))
        audit(fs, args.aosp)
        if args.variant:
            audit_variant(fs, args.variant, codec2_aidl=args.codec2_aidl, adb_auth=args.adb_auth)
        if args.usb_framework:
            from android.usb.verify_image import audit_usb_framework
            audit_usb_framework(fs, args.variant, args.usb_framework.resolve())
        if args.policy_inputs:
            audit_policy_inputs(fs)
            print("Verified three policy and mapping digest pairs and checked the ODM placeholder")
        if args.power_queue:
            audit_power_queue(fs)
        if args.boringssl_init:
            from check_boringssl_boot import check_image
            check_image(fs)
            print("Verified both regular ARM32 BoringSSL imports, labels and three init actions")
        if args.uncompressed:
            audit_apex_storage(fs)
