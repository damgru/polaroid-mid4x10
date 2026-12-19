#!/usr/bin/env python3
"""Build the AOSP minigbm C core for the isolated ARM display test."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def core_sources(source):
    bp = (source / "Android.bp").read_text()
    group = re.search(r'name: "minigbm_core_files",\s+srcs: \[(.*?)\]', bp, re.S)
    if not group:
        raise ValueError("Missing minigbm core module")
    files = re.findall(r'"([a-z0-9_]+\.c)"', group[1])
    if not {"drv.c", "drv_helpers.c", "rockchip.c", "dumb_driver.c"} <= set(files):
        raise ValueError("Incomplete minigbm core")
    return [source / name for name in files]


def build(aosp, mesa, out):
    source = aosp / "external/minigbm"
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948/bin/clang"
    libc = aosp / "bionic/libc"
    headers = [libc / path for path in ("include", "kernel/uapi", "kernel/uapi/asm-arm",
                                      "kernel/android/uapi")]
    headers += [aosp / path for path in ("system/core/libcutils/include", "system/core/libsystem/include",
                                        "system/logging/liblog/include", "system/core/libsync/include")]
    headers += [mesa / "deps/include", mesa / "deps/include/libdrm"]
    includes = [flag for path in headers for flag in ("-isystem", path)]
    name = "libmid4x10_minigbm_probe.so"
    if out.is_relative_to(aosp) or out.is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("Choose a new test directory outside the checkouts")
    if out.exists():
        raise FileExistsError(out)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        subprocess.run([clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
                        "-mthumb", "--sysroot=" + str(mesa / "sysroot"), "-nostdlibinc", *includes,
                        "-D_FILE_OFFSET_BITS=64", "-D_GNU_SOURCE=1", "-DANDROID_API_LEVEL=37",
                        "-Oz", "-fPIC", "-shared", "-fuse-ld=lld", "-Wl,--no-undefined",
                        "-Wl,-soname," + name, *core_sources(source), mesa / "deps/lib/libdrm.a",
                        "-lcutils", "-llog", "-lsync", "-lm", "-o", Path(tmp) / name], check=True)
        Path(tmp).rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "mesa", "out"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    build(args.aosp.resolve(), args.mesa.resolve(), args.out.resolve())
