"""ARM32 C++ compiler and Android platform headers for isolated HAL probes."""
from pathlib import Path


def toolchain(aosp, mesa, product, out):
    here = Path(__file__).resolve().parent
    if out.resolve().is_relative_to(here.parents[1]) or out.resolve().is_relative_to(aosp.resolve()):
        raise ValueError("Use a separate test directory")
    out.mkdir(parents=True, exist_ok=True)
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948"
    obj = product.resolve().parents[2] / "soong/.intermediates"
    headers = [clang / "android_libc++/platform/arm/include/c++/v1", clang / "include/c++/v1"]
    headers += [aosp / path for path in (
        "bionic/libc/include", "bionic/libc/kernel/uapi", "bionic/libc/kernel/uapi/asm-arm",
        "bionic/libc/kernel/android/uapi", "system/core/libcutils/include", "system/libbase/include",
        "system/core/libsystem/include", "system/logging/liblog/include", "system/libfmq/include",
        "system/libfmq/base", "system/core/libutils/include", "system/core/libutils/binder/include",
        "frameworks/native/libs/binder/include", "frameworks/native/libs/binder/ndk/include_cpp",
        "frameworks/native/libs/binder/ndk/include_ndk", "frameworks/native/libs/binder/ndk/include_platform")]
    flags = [clang / "bin/clang++", "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
             "-mthumb", "--sysroot=" + str(mesa / "sysroot"), "-nostdlibinc", "-nostdinc++",
             "-std=c++20", "-fno-rtti", "-fno-exceptions", "-D_FILE_OFFSET_BITS=64", "-D_GNU_SOURCE=1", "-DANDROID_API_LEVEL=37",
             "-Oz", "-fPIC", "-fuse-ld=lld", "-Wall", "-Wextra", "-Werror", "-Wl,--no-undefined",
             *[flag for path in headers for flag in ("-isystem", path)]]
    return obj, flags
