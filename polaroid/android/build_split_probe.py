#!/usr/bin/env python3
"""Build a privately signed Java base and its ARMv7-only JNI split for QEMU."""
import argparse
from pathlib import Path
import zipfile

if __package__:
    from .build_webview_probe import build_fixture
else:
    from build_webview_probe import build_fixture

SOURCE = Path(__file__).resolve().parents[1] / "ram/split_probe"


def arm_split(run, work, host, product):
    run("clang", "--target=armv7a-linux-androideabi37", "-fuse-ld=lld", "-nostdlib",
        "-shared", "-fPIC", "-Wl,-soname,libmidabi.so", "-Wl,-z,max-page-size=16384",
        SOURCE / "abi.c", "-o", "libmidabi.so")
    run(host / "bin/aapt2", "link", "-I", product / "system/framework/framework-res.apk",
        "--manifest", SOURCE / "arm.xml", "-o", "arm.apk")
    with zipfile.ZipFile(work / "arm.apk", "a") as archive:
        archive.write(work / "libmidabi.so", "lib/armeabi-v7a/libmidabi.so", zipfile.ZIP_DEFLATED)
    return {"arm.apk": "MidSplitArm.apk"}


def build(aosp, product, out):
    build_fixture(aosp, product, out, SOURCE, "MidSplitBase.apk", "Native.java",
                  lambda jdk: None, {}, split_builder=arm_split)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "product", "out"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    build(args.aosp, args.product, args.out)
