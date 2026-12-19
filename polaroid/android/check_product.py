#!/usr/bin/env python3
"""Check the actual AOSP product expansion for the RK3126 tablet."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess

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


def check(output):
    values = {}
    for line in output.splitlines():
        key, sep, value = line.partition("=")
        if sep and key in (*EXPECTED, "PRODUCT_VENDOR_PROPERTIES", "PRODUCT_USE_DYNAMIC_PARTITIONS"):
            values[key] = " ".join(shlex.split(value))
    for key, expected in EXPECTED.items():
        if values.get(key) != expected:
            raise SystemExit(f"{key}: expected {expected}, got {values.get(key)}")
    if values.get("PRODUCT_USE_DYNAMIC_PARTITIONS") not in ("", "false"):
        raise SystemExit("Unexpected dynamic partition configuration")
    properties = values.get("PRODUCT_VENDOR_PROPERTIES", "").split()
    for name, value in (("ro.zygote", "zygote32"), ("ro.config.low_ram", "true")):
        found = {v for prop in properties for k, _, v in [prop.partition("=")]
                 if k.rstrip("?") == name}
        if found != {value}:
            raise SystemExit(f"Expected {name}={value}, got {sorted(found)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    root = parser.parse_args().aosp.resolve()
    board = Path(__file__).with_name("mid4x10")
    for src in (*board.glob("*.mk"), board / "fstab.mid4x10", board / "mid4x10-storage.rc",
                board / "fstab.mid4x10.zram", board / "mid4x10-zram.rc",
                board / "sepolicy/vendor/file_contexts"):
        dest = root / "device/polaroid/mid4x10" / src.relative_to(board)
        if not dest.is_file() or dest.read_bytes() != src.read_bytes():
            raise SystemExit(f"Missing or different product file: {dest}")
    variables = [*EXPECTED, "PRODUCT_VENDOR_PROPERTIES", "PRODUCT_USE_DYNAMIC_PARTITIONS"]
    env = dict(os.environ, TARGET_PRODUCT=EXPECTED["TARGET_PRODUCT"],
               TARGET_RELEASE="aosp_current", TARGET_BUILD_VARIANT="userdebug")
    output = subprocess.check_output(
        ["build/soong/soong_ui.bash", "--dumpvars-mode", "--vars=" + " ".join(variables)],
        cwd=root, env=env, text=True)
    check(output)
    print("AOSP 17 API 37: Cortex-A7 ARMv7 NEON, 32-bit Zygote, low RAM, 160 dpi, 2 GiB system")


if __name__ == "__main__":
    main()
