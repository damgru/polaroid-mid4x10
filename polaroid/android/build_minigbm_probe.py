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


def probe_sources(source, temp):
    """Keep single-row CPU camera payloads out of llvmpipe tile padding."""
    files = core_sources(source)
    helper = source / "drv_helpers.c"
    text = helper.read_text()
    old = "aligned_height = ALIGN(aligned_height, MESA_LLVMPIPE_TILE_SIZE);"
    if text.count(old) != 1:
        raise ValueError("Unexpected minigbm dumb buffer alignment")
    replacement = """const uint64_t camera = BO_USE_CAMERA_WRITE | BO_USE_SW_READ_OFTEN |
                                BO_USE_SW_WRITE_OFTEN;
        if (format != DRM_FORMAT_R8 || height != 1 || use_flags != camera)
            """ + old
    copy = temp / helper.name
    copy.write_text(text.replace(old, replacement))
    files[files.index(helper)] = copy
    return files


def allocator_sources(aosp, obj, dest, headers):
    interfaces = aosp / "hardware/interfaces"
    frozen = interfaces / "graphics/allocator/aidl/aidl_api/android.hardware.graphics.allocator/3"
    common = interfaces / "common/aidl/aidl_api/android.hardware.common/2"
    graphics = interfaces / "graphics/common/aidl/aidl_api/android.hardware.graphics.common/7"
    package = "android/hardware/graphics/allocator"
    generated = dest / "generated"
    generated.mkdir()
    subprocess.run([obj.parents[1] / "host/linux-x86/bin/aidl", "--structured", "--lang=ndk",
                    "--stability=vintf", "--version=3", "--min_sdk_version=29",
                    "--hash=" + (frozen / ".hash").read_text().splitlines()[-1],
                    "-I", frozen, "-I", common, "-I", graphics, "-o", generated, "-h", generated,
                    *sorted((frozen / package).glob("*.aidl"))], check=True)
    headers.extend([generated, interfaces / "common/support/include",
                    obj / "hardware/interfaces/common/aidl/android.hardware.common-V2-ndk-source/gen/include",
                    aosp / "frameworks/native/libs/binder/include"])
    return [*sorted((generated / package).glob("*.cpp")), interfaces / "common/support/NativeHandle.cpp",
            aosp / "external/minigbm/cros_gralloc/aidl/Allocator.cpp",
            Path(__file__).resolve().parents[1] / "ram/allocator_probe.cpp"]


def gralloc(aosp, mesa, product, dest, includes, mapper5, allocator, yv12=False, camera_render=False):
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
    driver = source / "cros_gralloc_driver.cc"
    if camera_render:
        base = Path(__file__).resolve().parent
        patched = dest / driver.name
        patched.write_bytes(driver.read_bytes())
        for patch in ("mid4x10-vkms-gralloc.patch", "mid4x10-vkms-render.patch"):
            subprocess.run(["git", "apply", "--unidiff-zero", "-p2", base / patch], cwd=dest, check=True)
        driver = patched
        flags.extend(["-iquote", base / "vkms"])
    subprocess.run([clang / "bin/clang++", "-std=c++20", "-nostdinc++",
                    "-isystem", clang / "android_libc++/platform/arm/include/c++/v1",
                    "-isystem", clang / "include/c++/v1", *flags, "-shared",
                    "-Wl,--no-undefined", "-Wl,-soname," + name,
                    driver, source / "cros_gralloc_helpers.cc",
                    source / "cros_gralloc_buffer.cc", source / "gralloc0/gralloc0.cc",
                    dest / "libmid4x10_minigbm_probe.so", dma, aidl / common / variant / (common + ".so"),
                    product / "system/lib/libbinder_ndk.so", "-lcutils", "-llog", "-lsync",
                    "-lnativewindow", "-o", dest / name], check=True)

    if camera_render:
        driver.unlink()
        return

    if mapper5:
        graphics = obj / "hardware/interfaces/graphics"
        headers = [aosp / path for path in (
            "hardware/interfaces/graphics/mapper/stable-c/include",
            "hardware/interfaces/graphics/mapper/stable-c/implutils/include",
            "frameworks/native/libs/gralloc/types/include", "system/libhidl/base/include",
            "system/libfmq/base", "system/libhidl/transport/include", "system/core/libutils/include",
            "system/core/libutils/binder/include", "system/libhwbinder/include",
            "system/core/libsystem/include", "system/core/libprocessgroup/include")]
        syslib = product / "system/lib"
        if allocator:
            extra = allocator_sources(aosp, obj, dest, headers)
            extra += [syslib / lib for lib in ("libbinder.so", "libbase.so", "android.hardware.common-V2-ndk.so")]
        else:
            headers.append(graphics / "allocator/aidl/android.hardware.graphics.allocator-V2-ndk-source/gen/include")
            extra = [syslib / "android.hardware.graphics.allocator-V2-ndk.so"]
        for base in (graphics, obj / "system/libhidl/transport"):
            headers.extend(sorted(base.glob("*/*/*_genc++_headers/gen")))
        name = "mapper.minigbm.so"
        if yv12:
            extra.append("-DYV12_TEST")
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
                            common + ".so")], *extra,
                        "-lcutils", "-llog", "-lsync", "-lnativewindow", "-o", dest / name], check=True)

    # Use the same u_gralloc archive linked into EGL, including automatic backend selection.
    util = mesa / "mesa/src/util"
    source = Path(__file__).resolve().parents[1] / "ram/gralloc_probe.c"
    name = "libmid4x10_gralloc_probe.so"
    subprocess.run([clang / "bin/clang", *flags, "-shared", "-Wl,--no-undefined",
                    "-Wl,-soname," + name, "-I", aosp / "external/mesa3d/src", source,
                    source.with_name("atomic_probe.c"),
                    *(["-DALLOCATOR_TEST"] if allocator else []),
                    *(["-DMAPPER5_TEST", dest / "mapper.minigbm.so"] if mapper5 else []),
                    util / "u_gralloc/lib_mesa_u_gralloc.a", util / "libmesa_util.a",
                    mesa / "deps/lib/libdrm.a", "-lhardware", "-lcutils", "-llog", "-lc++",
                    "-lm", "-lz", "-o", dest / name], check=True)


def build(aosp, mesa, out, product=None, mapper5=False, allocator=False, yv12=False, camera_render=False):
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
    with (tempfile.TemporaryDirectory(dir=out.parent) as tmp,
          tempfile.TemporaryDirectory(dir=out.parent) as src):
        sources = probe_sources(source, Path(src))
        subprocess.run([clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
                        "-mthumb", "--sysroot=" + str(mesa / "sysroot"), "-nostdlibinc", *includes,
                        "-D_FILE_OFFSET_BITS=64", "-D_GNU_SOURCE=1", "-DANDROID_API_LEVEL=37",
                        "-Oz", "-fPIC", "-shared", "-fuse-ld=lld", "-Wl,--no-undefined",
                        "-Wl,-soname," + name, "-iquote", source, *sources, mesa / "deps/lib/libdrm.a",
                        "-lcutils", "-llog", "-lsync", "-lm", "-o", Path(tmp) / name], check=True)
        if product:
            gralloc(aosp, mesa, product.resolve(), Path(tmp), includes, mapper5, allocator, yv12, camera_render)
        Path(tmp).rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "mesa", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--gralloc-product", type=Path)
    parser.add_argument("--mapper5", action="store_true")
    parser.add_argument("--allocator", action="store_true", help="include the Binder allocator and Mapper 5")
    parser.add_argument("--yv12", action="store_true", help="exercise the two AVC output buffer layouts")
    parser.add_argument("--camera-render", action="store_true", help="build only the VKMS camera import client")
    args = parser.parse_args()
    if args.camera_render and (not args.gralloc_product or args.mapper5 or args.allocator):
        parser.error("--camera-render requires --gralloc-product without mapper or allocator")
    if args.yv12 and not args.allocator:
        parser.error("--yv12 requires --allocator")
    args.mapper5 |= args.allocator
    if args.mapper5 and not args.gralloc_product:
        parser.error("--mapper5 and --allocator require --gralloc-product")
    build(args.aosp.resolve(), args.mesa.resolve(), args.out.resolve(), args.gralloc_product, args.mapper5, args.allocator,
          args.yv12, args.camera_render)
