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


def gralloc(aosp, mesa, product, dest, includes, mapper5):
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948"
    obj = product.parents[2] / "soong/.intermediates"
    source = aosp / "external/minigbm/cros_gralloc"
    aidl = obj / "hardware/interfaces/graphics/common/aidl"
    common = "android.hardware.graphics.common-V7-ndk"
    headers = [aosp / path for path in (
        "system/memory/libdmabufheap/include", "system/libbase/include",
        "frameworks/native/libs/arect/include", "frameworks/native/libs/nativebase/include",
        "frameworks/native/libs/nativewindow/include", "frameworks/native/libs/nativewindow/include-private",
        "frameworks/native/libs/binder/ndk/include_cpp", "frameworks/native/libs/binder/ndk/include_ndk",
        "frameworks/native/libs/binder/ndk/include_platform", "hardware/libhardware/include",
        "hardware/libhardware/include_all", "external/minigbm")]
    headers += [aidl / (common + "-source/gen/include"), source]
    flags = ["--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7", "-mthumb",
             "--sysroot=" + str(mesa / "sysroot"), "-nostdlibinc", *includes,
             "-D_FILE_OFFSET_BITS=64", "-D_GNU_SOURCE=1", "-DANDROID_API_LEVEL=37",
             "-Oz", "-fPIC", "-fuse-ld=lld"]
    flags += [flag for path in headers for flag in ("-isystem", path)]
    variant = "android_arm_armv7-a-neon_cortex-a7_shared"
    dma = obj / "system/memory/libdmabufheap/libdmabufheap" / variant / "libdmabufheap.so"
    name = "gralloc.minigbm.so"
    subprocess.run([clang / "bin/clang++", "-std=c++20", "-nostdinc++",
                    "-isystem", clang / "android_libc++/platform/arm/include/c++/v1",
                    "-isystem", clang / "include/c++/v1", *flags, "-shared",
                    "-Wl,--no-undefined", "-Wl,-soname," + name,
                    source / "cros_gralloc_driver.cc", source / "cros_gralloc_helpers.cc",
                    source / "cros_gralloc_buffer.cc", source / "gralloc0/gralloc0.cc",
                    dest / "libmid4x10_minigbm_probe.so", dma, aidl / common / variant / (common + ".so"),
                    product / "system/lib/libbinder_ndk.so", "-lcutils", "-llog", "-lsync",
                    "-lnativewindow", "-o", dest / name], check=True)

    if mapper5:
        graphics = obj / "hardware/interfaces/graphics"
        headers = [aosp / path for path in (
            "hardware/interfaces/graphics/mapper/stable-c/include",
            "hardware/interfaces/graphics/mapper/stable-c/implutils/include",
            "frameworks/native/libs/gralloc/types/include", "system/libhidl/base/include",
            "system/libfmq/base", "system/libhidl/transport/include", "system/core/libutils/include",
            "system/core/libutils/binder/include", "system/libhwbinder/include",
            "system/core/libsystem/include", "system/core/libprocessgroup/include")]
        headers += [graphics / "allocator/aidl/android.hardware.graphics.allocator-V2-ndk-source/gen/include"]
        for base in (graphics, obj / "system/libhidl/transport"):
            headers.extend(sorted(base.glob("*/*/*_genc++_headers/gen")))
        syslib = product / "system/lib"
        name = "mapper.minigbm.so"
        subprocess.run([clang / "bin/clang++", "-std=c++20", "-nostdinc++",
                        "-isystem", clang / "android_libc++/platform/arm/include/c++/v1",
                        "-isystem", clang / "include/c++/v1", *flags, "-shared",
                        *[flag for path in headers for flag in ("-isystem", path)],
                        "-Wl,--no-undefined", "-Wl,-soname," + name,
                        source / "mapper_stablec/Mapper.cpp", source / "gralloc4/CrosGralloc4Utils.cc",
                        Path(__file__).resolve().parents[1] / "ram/mapper_probe.cpp",
                        dest / "gralloc.minigbm.so", dest / "libmid4x10_minigbm_probe.so",
                        *[syslib / lib for lib in ("libgralloctypes.so", "libhidlbase.so",
                            "libutils.so", "libbinder_ndk.so", "android.hardware.graphics.mapper@4.0.so",
                            "android.hardware.graphics.allocator-V2-ndk.so", common + ".so")],
                        "-lcutils", "-llog", "-lsync", "-lnativewindow", "-o", dest / name], check=True)

    # Use the same u_gralloc archive linked into EGL, including automatic backend selection.
    util = mesa / "mesa/src/util"
    source = Path(__file__).resolve().parents[1] / "ram/gralloc_probe.c"
    name = "libmid4x10_gralloc_probe.so"
    subprocess.run([clang / "bin/clang", *flags, "-shared", "-Wl,--no-undefined",
                    "-Wl,-soname," + name, "-I", aosp / "external/mesa3d/src", source,
                    *(["-DMAPPER5_TEST", dest / "mapper.minigbm.so"] if mapper5 else []),
                    util / "u_gralloc/lib_mesa_u_gralloc.a", util / "libmesa_util.a",
                    mesa / "deps/lib/libdrm.a", "-lhardware", "-lcutils", "-llog", "-lc++",
                    "-lm", "-lz", "-o", dest / name], check=True)


def build(aosp, mesa, out, product=None, mapper5=False):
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
        if product:
            gralloc(aosp, mesa, product.resolve(), Path(tmp), includes, mapper5)
        Path(tmp).rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "mesa", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--gralloc-product", type=Path)
    parser.add_argument("--mapper5", action="store_true")
    args = parser.parse_args()
    if args.mapper5 and not args.gralloc_product:
        parser.error("--mapper5 requires --gralloc-product")
    build(args.aosp.resolve(), args.mesa.resolve(), args.out.resolve(), args.gralloc_product, args.mapper5)
