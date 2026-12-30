#!/usr/bin/env python3
"""Check the actual AOSP product expansion for the RK3126 tablet."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys

EXPECTED = {
    "TARGET_PRODUCT": "polaroid_mid4x10",
    "TARGET_DEVICE": "mid4x10",
    "TARGET_ARCH": "arm",
    "TARGET_ARCH_VARIANT": "armv7-a-neon",
    "TARGET_CPU_VARIANT": "cortex-a7",
    "TARGET_CPU_ABI": "armeabi-v7a",
    "PLATFORM_VERSION": "17",
    "PLATFORM_SDK_VERSION": "37",
    "TARGET_BUILD_VARIANT": "userdebug",
    "PRODUCT_CHARACTERISTICS": "tablet",
    "PRODUCT_COMPRESSED_APEX": "false",
    "PRODUCT_ENABLE_UFFD_GC": "true",
    "BOARD_SYSTEMIMAGE_PARTITION_SIZE": "2147483648",
    "TARGET_COPY_OUT_VENDOR": "system/vendor",
    "TARGET_COPY_OUT_PRODUCT": "system/product",
    "TARGET_COPY_OUT_SYSTEM_EXT": "system/system_ext",
    "TARGET_SCREEN_DENSITY": "160",
    "PRODUCT_AAPT_PREF_CONFIG": "mdpi",
}


NETWORK = {"com.android.bt", "android.hardware.bluetooth-service.default",
           "com.android.tethering", "com.android.wifi", "netd", "wpa_supplicant"}
SENSORS = {"android.hardware.sensors-service.mid4x10"}
HEALTH = {"android.hardware.health-service.example", "filterPowerSupplyEvents.o"}
POWER_SERVICE = "android.hardware.power-service.example"
AUDIO = {"com.android.hardware.audio", "audio_effects_config.xml"}

GRAPHICS = {
    "surfaceflinger", "android.hardware.graphics.allocator-service.minigbm", "mapper.minigbm",
    "gralloc.minigbm", "android.hardware.composer.hwc3-service.drm", "libgallium_dri",
    "libEGL_mid4x10", "libGLESv1_CM_mid4x10", "libGLESv2_mid4x10",
}


BOARD = "device/polaroid/mid4x10"
PRIVATE = "vendor/polaroid/mid4x10"
VM_PRODUCT = "polaroid_mid4x10_vm"
# AOSP reference services installed directly under vendor/bin/hw bypass
# checks for the two VM-only APEX names.
REFERENCE_SERVICES = {
    "android.hardware.security.keymint-service",
    "android.hardware.security.keymint-service.nonsecure",
    "android.hardware.gatekeeper-service.nonsecure",
}
VM_HAL = {"com.android.hardware.keymint.rust_nonsecure", "com.android.hardware.gatekeeper.nonsecure"}
BOARD_FLAGS = {
    "BOARD_USES_METADATA_PARTITION": "true",
    "DEVICE_MANIFEST_FILE": BOARD + "/manifest.xml",
    "BOARD_SEPOLICY_VERS": "202604",
    "BOARD_WPA_SUPPLICANT_DRIVER": "NL80211",
    "WIFI_HIDL_UNIFIED_SUPPLICANT_SERVICE_RC_ENTRY": "false",
    "SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS": BOARD + "/sepolicy/system_ext",
    "BOARD_VENDOR_SEPOLICY_DIRS": BOARD + "/sepolicy/vendor",
    "DEVICE_PACKAGE_OVERLAYS": BOARD + "/overlay",
}
FSTAB_DEST = "system/etc/fstab.mid4x10"
INSTALL = {
    "system/system_ext/etc/init/mid4x10-prng.rc": BOARD + "/mid4x10-prng.rc",
    "system/vendor/etc/permissions/android.software.app_widgets.xml":
        "frameworks/native/data/etc/android.software.app_widgets.xml",
    **{f"system/etc/{path}": f"{BOARD}/{Path(path).name}" for path in
       ("fstab.mid4x10", "fstab.mid4x10.zram", "init/mid4x10-storage.rc",
        "init/mid4x10-zram.rc", "init/mid4x10-usb.rc")},
    **{f"system/vendor/etc/{path}": f"{BOARD}/{Path(path).name}" for path in
       ("audio_policy_configuration.xml", "init/mid4x10-wifi.rc", "wifi/wpa_supplicant.conf", "ueventd.rc")},
    **{f"system/vendor/etc/{name}": f"frameworks/av/services/audiopolicy/config/{name}" for name in
       ("audio_policy_volumes.xml", "default_volume_tables.xml")},
    **{f"system/vendor/etc/permissions/android.hardware.{feature}.xml":
       f"frameworks/native/data/etc/android.hardware.{feature}.xml" for feature in
       ("wifi", "bluetooth", "bluetooth_le", "sensor.accelerometer")},
    **{f"system/vendor/firmware/{path}": f"{PRIVATE}/{path}" for path in
       ("silead/midb147pce51.fw", "rtlwifi/rtl8723bs_nic.bin")},
    **{f"system/vendor/firmware/rtl_bt/rtl8723bs_{part}.bin": f"{PRIVATE}/rtl_bt/rtl8723bs_VQ0_{part}"
       for part in ("fw", "config")},
}


def install_files(vm=False):
    if vm:
        return {**INSTALL, FSTAB_DEST: BOARD + "/fstab.mid4x10.vm"}
    return INSTALL


def check_install(values, vm=False):
    for key, expected in BOARD_FLAGS.items():
        if vm and key == "BOARD_VENDOR_SEPOLICY_DIRS":
            expected += " " + BOARD + "/sepolicy/vm"
        if vm and key == "SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS":
            expected += " " + BOARD + "/sepolicy/vm_system_ext"
        if values.get(key) != expected:
            raise SystemExit(f"Unexpected {key}: {values.get(key)}")
    copies = {}
    for entry in values.get("PRODUCT_COPY_FILES", "").split():
        source, destination, *_ = entry.split(":")
        copies.setdefault(destination, set()).add(source)
    for destination, source in install_files(vm).items():
        if copies.get(destination) != {source}:
            raise SystemExit(f"Missing or conflicting install rule for {destination}")
    props = values.get("PRODUCT_PRODUCT_PROPERTIES", "").split()
    for profile in ("a2dp.source", "avrcp.target", "gatt", "hid.host", "opp"):
        key = f"bluetooth.profile.{profile}.enabled"
        if {p.split("=", 1)[1] for p in props if p.startswith(key + "=")} != {"true"}:
            raise SystemExit(f"Expected {key}=true")


PROP_VARS = ("PRODUCT_SYSTEM_PROPERTIES", "PRODUCT_VENDOR_PROPERTIES", "PRODUCT_PRODUCT_PROPERTIES",
             "PRODUCT_ODM_PROPERTIES", "PRODUCT_SYSTEM_EXT_PROPERTIES")
FULL_VARS = (*BOARD_FLAGS, "PRODUCT_COPY_FILES")


def check(output, *, graphics=False, full=False, vm=False):
    values = {}
    for line in output.splitlines():
        key, sep, value = line.partition("=")
        if sep and key in (*EXPECTED, *FULL_VARS, *PROP_VARS, "PRODUCT_PACKAGES_DEBUG", "PRODUCT_PACKAGES", "PRODUCT_USE_DYNAMIC_PARTITIONS"):
            values[key] = " ".join(shlex.split(value))
    for key, expected in EXPECTED.items():
        if vm and key == "TARGET_PRODUCT":
            expected = VM_PRODUCT
        if values.get(key) != expected:
            raise SystemExit(f"{key}: expected {expected}, got {values.get(key)}")
    if values.get("PRODUCT_USE_DYNAMIC_PARTITIONS") not in ("", "false"):
        raise SystemExit("Unexpected dynamic partition configuration")
    for name, value in (("ro.hw_timeout_multiplier", "50"), ("service.sf.prime_shader_cache", "0")):
        settings = [(source, prop) for source in PROP_VARS for prop in values.get(source, "").split()
                    if prop.partition("=")[0].rstrip("?") == name]
        if settings != ([("PRODUCT_SYSTEM_PROPERTIES", f"{name}={value}")] if vm else []):
            raise SystemExit(f"Expected {name}={value} only on the VM system partition")
    selectors = [(source, prop) for source in PROP_VARS for prop in values.get(source, "").split()
                 if prop.partition("=")[0].rstrip("?") == "media.c2.hal.selection"]
    if selectors != [("PRODUCT_VENDOR_PROPERTIES", "media.c2.hal.selection=aidl")]:
        raise SystemExit("Expected media.c2.hal.selection=aidl only in vendor properties")
    adb = [(source, prop) for source in PROP_VARS for prop in values.get(source, "").split()
           if prop.partition("=")[0].rstrip("?") == "ro.adb.secure"]
    if adb != [("PRODUCT_SYSTEM_PROPERTIES", "ro.adb.secure=1")]:
        raise SystemExit("Expected ro.adb.secure=1 only in system properties")
    properties = values.get("PRODUCT_VENDOR_PROPERTIES", "").split()
    required = {"ro.zygote": "zygote32", "ro.config.low_ram": "true"}
    missing = AUDIO.difference(values.get("PRODUCT_PACKAGES", "").split())
    if missing:
        raise SystemExit(f"Missing audio modules: {sorted(missing)}")
    missing = NETWORK.difference(values.get("PRODUCT_PACKAGES", "").split())
    if missing:
        raise SystemExit(f"Missing network modules: {sorted(missing)}")
    declared = values.get("PRODUCT_PACKAGES", "").split()
    packages = set(declared)
    debug = set(values.get("PRODUCT_PACKAGES_DEBUG", "").split())
    direct = {name.partition(":")[0] for name in packages}
    debug_only = {name.partition(":")[0] for name in debug}
    if (direct | debug_only) & REFERENCE_SERVICES:
        raise SystemExit("Unexpected standalone reference security service")
    if direct & VM_HAL or debug_only & VM_HAL != (VM_HAL if vm else set()):
        raise SystemExit("VM reference HALs must be confined to the VM debug package list")
    if not HEALTH <= packages:
        raise SystemExit("Missing AOSP Health AIDL service or power supply filter")
    if (declared.count(POWER_SERVICE) != 1 or POWER_SERVICE in debug
            or "com.android.hardware.power" in packages | debug):
        raise SystemExit("Expected one standalone AIDL Power service without the Power APEX")
    if not SENSORS <= packages or "com.android.hardware.sensors" in packages:
        raise SystemExit("Expected the board accelerometer service without the example sensors APEX")
    if full:
        check_install(values, vm)
    if graphics or full:
        required.update({"ro.hardware.egl": "mid4x10", "ro.hardware.gralloc": "minigbm",
                         "ro.opengles.version": "131072"})
        missing = GRAPHICS.difference(values.get("PRODUCT_PACKAGES", "").split())
        if missing:
            raise SystemExit(f"Missing graphics modules: {sorted(missing)}")
    for name, value in required.items():
        found = {v for prop in properties for k, _, v in [prop.partition("=")]
                 if k.rstrip("?") == name}
        if found != {value}:
            raise SystemExit(f"Expected {name}={value}, got {sorted(found)}")


def check_touch(root):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import extract_touch
    directory = root / "vendor/polaroid/mid4x10/silead"
    if directory.exists():
        source = directory / extract_touch.NAME
        if directory.is_symlink() or source.is_symlink():
            raise ValueError("Expected private Silead directory and regular firmware file")
        extract_touch.validate(extract_touch.read_local(source, 39072))


def check_panel_controller(root):
    composer = root / "external/drm_hwcomposer"
    if b"MID4X10-HWC level=" in (composer / "hwc/HwcDisplay.cpp").read_bytes():
        raise SystemExit("Remove the VM brightness probe before building the tablet product")
    subprocess.run(["git", "apply", "--reverse", "--check",
                    Path(__file__).resolve().with_name("mid4x10-pwm-unblank.patch")],
                   cwd=composer, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("--full", action="store_true", help="require Mesa, firmware and all device copy rules")
    parser.add_argument("--vm", action="store_true", help="check the disposable QEMU userdebug product")
    args = parser.parse_args()
    root = args.aosp.resolve()
    board = Path(__file__).with_name("mid4x10")
    check_touch(root)
    wifi = root / "vendor/polaroid/mid4x10/rtlwifi"
    if wifi.exists():
        import extract_wifi
        extract_wifi.load(wifi)
    rtl = root / "vendor/polaroid/mid4x10/rtl_bt"
    if rtl.exists():
        sys.path.insert(0, str(board.resolve().parents[1] / "ram"))
        import rtl_vq0
        rtl_vq0.pair(rtl)
    for src in (board / "sepolicy/system_ext/mediacodeclist_generator.te",
                board / "sepolicy/system_ext/property_contexts",
                board / "sepolicy/system_ext/storage.te", board / "sepolicy/system_ext/file_contexts",
                *board.glob("sepolicy/vm/*"), *board.glob("sepolicy/vm_system_ext/*"),
                *board.glob("overlay/**/*.xml"), *board.glob("sensors/*"), board / "sepolicy/vendor/sensors.te",
                board / "sepolicy/vendor/genfs_contexts", *board.glob("*.mk"), board / "mid4x10-storage.rc",
                board / ("fstab.mid4x10.vm" if args.vm else "fstab.mid4x10"),
                board / "fstab.mid4x10.zram", board / "mid4x10-zram.rc",
                board / "mid4x10-prng.rc",
                board / "ueventd.rc", board / "sepolicy/vendor/bluetooth.te", board / "sepolicy/vendor/firmware.te",
                board / "sepolicy/vendor/graphics.te", board / "sepolicy/vendor/storage.te",
                board / "sepolicy/vendor/audio.te", board / "sepolicy/vendor/power.te",
                board / "sepolicy/vendor/service_contexts",
                board / "mid4x10-wifi.rc", board / "wpa_supplicant.conf", board / "mid4x10-usb.rc",
                board / "manifest.xml", board / "audio_policy_configuration.xml", board / "sepolicy/vendor/file_contexts"):
        dest = root / "device/polaroid/mid4x10" / src.relative_to(board)
        if not dest.is_file() or dest.read_bytes() != src.read_bytes():
            raise SystemExit(f"Missing or different product file: {dest}")
    variables = [*EXPECTED, *PROP_VARS, "PRODUCT_USE_DYNAMIC_PARTITIONS"]
    graphics = (root / "device/polaroid/mid4x10/mesa/mesa.mk").is_file()
    variables.extend(["PRODUCT_PACKAGES", "PRODUCT_PACKAGES_DEBUG"])
    if args.full:
        from ram.mesa_files import DRIVERS, dependencies
        if not args.vm:
            check_panel_controller(root)
        mesa = root / BOARD / "mesa"
        if not graphics or not (mesa / "Android.bp").is_file():
            raise SystemExit("Missing private Mesa package")
        for driver in DRIVERS:
            dependencies(mesa / driver)
        for source in install_files(args.vm).values():
            if not (root / source).is_file():
                raise SystemExit(f"Missing install source: {source}")
        variables.extend(FULL_VARS)
    subprocess.run(["git", "apply", "--reverse", "--check",
                    Path(__file__).resolve().with_name("mid4x10-wired.patch")],
                   cwd=root / "hardware/interfaces", check=True)
    subprocess.run(["git", "apply", "--reverse", "--check",
                    Path(__file__).resolve().with_name("mid4x10-apex.patch")],
                   cwd=root / "system/apex", check=True)
    connectivity = root / "packages/modules/Connectivity"
    header = board.parent / "Mid4x10Network.h"
    staged = connectivity / "bpf/loader" / header.name
    if not staged.is_file() or staged.read_bytes() != header.read_bytes():
        raise SystemExit(f"Missing or different network header: {staged}")
    subprocess.run(["git", "apply", "--reverse", "--check",
                    Path(__file__).resolve().with_name("mid4x10-network.patch")],
                   cwd=connectivity, check=True)
    env = dict(os.environ, TARGET_PRODUCT=VM_PRODUCT if args.vm else EXPECTED["TARGET_PRODUCT"],
               TARGET_RELEASE="aosp_current", TARGET_BUILD_VARIANT="userdebug")
    output = subprocess.check_output(
        ["build/soong/soong_ui.bash", "--dumpvars-mode", "--vars=" + " ".join(variables)],
        cwd=root, env=env, text=True)
    check(output, graphics=graphics, full=args.full, vm=args.vm)
    if args.full:
        print(f"Checked ARM32 Mesa, Bluetooth profiles and {len(INSTALL)} board file destinations")
    print("AOSP 17 API 37: Cortex-A7 ARMv7 NEON, 32-bit Zygote, low RAM, 160 dpi, 2 GiB system")


if __name__ == "__main__":
    main()
