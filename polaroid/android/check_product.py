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
AUDIO = {"com.android.hardware.audio", "audio_effects_config.xml"}

GRAPHICS = {
    "surfaceflinger", "android.hardware.graphics.allocator-service.minigbm", "mapper.minigbm",
    "gralloc.minigbm", "android.hardware.composer.hwc3-service.drm", "libgallium_dri",
    "libEGL_mid4x10", "libGLESv1_CM_mid4x10", "libGLESv2_mid4x10",
}


def check(output, *, graphics=False):
    values = {}
    for line in output.splitlines():
        key, sep, value = line.partition("=")
        if sep and key in (*EXPECTED, "PRODUCT_PACKAGES", "PRODUCT_VENDOR_PROPERTIES", "PRODUCT_USE_DYNAMIC_PARTITIONS"):
            values[key] = " ".join(shlex.split(value))
    for key, expected in EXPECTED.items():
        if values.get(key) != expected:
            raise SystemExit(f"{key}: expected {expected}, got {values.get(key)}")
    if values.get("PRODUCT_USE_DYNAMIC_PARTITIONS") not in ("", "false"):
        raise SystemExit("Unexpected dynamic partition configuration")
    properties = values.get("PRODUCT_VENDOR_PROPERTIES", "").split()
    required = {"ro.zygote": "zygote32", "ro.config.low_ram": "true"}
    missing = AUDIO.difference(values.get("PRODUCT_PACKAGES", "").split())
    if missing:
        raise SystemExit(f"Missing audio modules: {sorted(missing)}")
    missing = NETWORK.difference(values.get("PRODUCT_PACKAGES", "").split())
    if missing:
        raise SystemExit(f"Missing network modules: {sorted(missing)}")
    packages = set(values.get("PRODUCT_PACKAGES", "").split())
    if not HEALTH <= packages:
        raise SystemExit("Missing AOSP Health AIDL service or power supply filter")
    if not SENSORS <= packages or "com.android.hardware.sensors" in packages:
        raise SystemExit("Expected the board accelerometer service without the example sensors APEX")
    if graphics:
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    root = parser.parse_args().aosp.resolve()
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
    for src in (*board.glob("overlay/**/*.xml"), *board.glob("sensors/*"), board / "sepolicy/vendor/sensors.te",
                board / "sepolicy/vendor/genfs_contexts", *board.glob("*.mk"), board / "fstab.mid4x10", board / "mid4x10-storage.rc",
                board / "fstab.mid4x10.zram", board / "mid4x10-zram.rc",
                board / "ueventd.rc", board / "sepolicy/vendor/bluetooth.te", board / "sepolicy/vendor/firmware.te",
                board / "mid4x10-wifi.rc", board / "wpa_supplicant.conf", board / "mid4x10-usb.rc",
                board / "audio_policy_configuration.xml", board / "sepolicy/vendor/file_contexts"):
        dest = root / "device/polaroid/mid4x10" / src.relative_to(board)
        if not dest.is_file() or dest.read_bytes() != src.read_bytes():
            raise SystemExit(f"Missing or different product file: {dest}")
    variables = [*EXPECTED, "PRODUCT_VENDOR_PROPERTIES", "PRODUCT_USE_DYNAMIC_PARTITIONS"]
    graphics = (root / "device/polaroid/mid4x10/mesa/mesa.mk").is_file()
    variables.append("PRODUCT_PACKAGES")
    subprocess.run(["git", "apply", "--reverse", "--check",
                    Path(__file__).resolve().with_name("mid4x10-wired.patch")],
                   cwd=root / "hardware/interfaces", check=True)
    connectivity = root / "packages/modules/Connectivity"
    header = board.parent / "Mid4x10Network.h"
    staged = connectivity / "bpf/loader" / header.name
    if not staged.is_file() or staged.read_bytes() != header.read_bytes():
        raise SystemExit(f"Missing or different network header: {staged}")
    subprocess.run(["git", "apply", "--reverse", "--check",
                    Path(__file__).resolve().with_name("mid4x10-network.patch")],
                   cwd=connectivity, check=True)
    env = dict(os.environ, TARGET_PRODUCT=EXPECTED["TARGET_PRODUCT"],
               TARGET_RELEASE="aosp_current", TARGET_BUILD_VARIANT="userdebug")
    output = subprocess.check_output(
        ["build/soong/soong_ui.bash", "--dumpvars-mode", "--vars=" + " ".join(variables)],
        cwd=root, env=env, text=True)
    check(output, graphics=graphics)
    print("AOSP 17 API 37: Cortex-A7 ARMv7 NEON, 32-bit Zygote, low RAM, 160 dpi, 2 GiB system")


if __name__ == "__main__":
    main()
