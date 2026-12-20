#!/usr/bin/env python3
"""Build a synthetic YV12 EGL sampler test with a trusted VM Mesa toolchain."""
import argparse
import ast
from configparser import ConfigParser
from pathlib import Path
import subprocess


def build(aosp, product, mesa, out):
    src = Path(__file__).resolve().parents[1]
    if any(out.resolve().is_relative_to(root.resolve()) for root in (src.parent, aosp, product, mesa)):
        raise ValueError("Use a new private directory outside the source and build trees")
    config = ConfigParser(interpolation=None)
    with (mesa / "arm.ini").open() as stream:
        config.read_file(stream)
    cc = ast.literal_eval(config["binaries"]["c"])
    flags = ast.literal_eval(config["built-in options"]["c_args"])
    if "--target=armv7a-linux-androideabi37" not in cc:
        raise ValueError("Expected the Android 17 ARMv7 Mesa toolchain")
    headers = ("libs/nativewindow/include", "libs/arect/include", "opengl/include")
    out.mkdir(mode=0o700)
    subprocess.run([*cc, *flags, *["-I" + str(aosp / "frameworks/native" / h) for h in headers],
                    "-std=gnu11", "-Wall", "-Werror", "-O1", src / "ram/yv12.c",
                    "-o", out / "yv12", "-fuse-ld=lld", "-Wl,--threads=1",
                    "-L" + str(product / "system/lib"), "-lEGL", "-lGLESv2", "-lnativewindow"],
                   check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "product", "mesa", "out"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    build(args.aosp, args.product, args.mesa, args.out)
