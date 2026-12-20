#!/usr/bin/env python3
"""Build a synthetic AVC client for the stock Android 5.1.1 MediaCodec service."""
import argparse
from pathlib import Path
import subprocess
import sys

if __package__:
    from .build_codec_probe import fixture
    from .build_stock_avc import frame_table
else:
    from build_codec_probe import fixture
    from build_stock_avc import frame_table

SOURCE = Path(__file__).resolve().parents[1] / "ram/stock_omx.c"


def header(assets):
    csd = "".join("static const uint8_t " + name + "[] = {" +
                  ",".join(map(str, assets[name])) + "};\n" for name in ("sps", "pps"))
    return csd + frame_table([assets[f"frame{i}"] for i in range(len(assets) - 2)])


def idr_assets():
    sys.path.insert(0, str(SOURCE.parents[1]))
    from ram import h264_frame
    prefix = bytes([0, 0, 0, 1])
    _, sps, pps = h264_frame.headers().split(prefix)
    return {"sps": prefix + sps, "pps": prefix + pps, "frame0": h264_frame.idr()}


def build(aosp, out, dest, pool=False, hantro_idr=False, gles=False):
    if gles and not hantro_idr:
        raise ValueError("--gles requires --hantro-idr")
    if hantro_idr and not pool:
        raise ValueError("--hantro-idr requires --binder-pool")
    dest = dest.resolve()
    if any(dest.is_relative_to(path.resolve()) for path in (aosp, out, SOURCE.parents[2])):
        raise ValueError("Choose a new private destination outside the source and build trees")
    dest.mkdir(mode=0o700)
    (dest / "stock_omx_frames.h").write_text(header(idr_assets() if hantro_idr else fixture()))
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948b"
    ndk = out / "soong/ndk/sysroot"
    libs = ndk / "usr/lib/arm-linux-androideabi/22"
    extra = []
    if pool:
        obj = dest / "pool.o"
        lib = out / "target/product/mid4x10/system/lib"
        includes = ("frameworks/native/libs/binder/include", "system/core/libutils/include",
                    "system/core/libcutils/include", "system/logging/liblog/include", "system/libbase/include",
                    clang / "android_libc++/platform/arm/include/c++/v1", clang / "include/c++/v1",
                    "bionic/libc/include", "bionic/libc/kernel/uapi/asm-arm",
                    "bionic/libc/kernel/uapi", "bionic/libc/kernel/android/uapi")
        subprocess.run([clang / "bin/clang++", "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
                        "-mthumb", "-std=c++20", "-nostdlibinc", "-nostdinc++", "-fno-exceptions",
                        "-fno-rtti", "-Oz", "-fPIE", *[f"-isystem{aosp / path}" for path in includes],
                        "-c", SOURCE.with_name("stock_pool.cpp"), "-o", obj], check=True)
        extra = ["-DBINDER_POOL", obj, lib / "libbinder.so", lib / "libutils.so"]
    if hantro_idr:
        extra.append("-DHANTRO_IDR")
    if gles:
        extra.extend(["-DOMX_GLES", SOURCE.with_name("stock_gles.c"), "-lEGL", "-lGLESv2"])
    binary = dest / "stock_omx"
    subprocess.run([clang / "bin/clang", "--target=armv7a-linux-androideabi22", "-mcpu=cortex-a7",
                    "-mfpu=neon", "-mthumb", "-Oz", "-Wall", "-Wextra", "-Werror",
                    "-fPIE", "-pie", "-nostdlib", "-fuse-ld=lld", f"--sysroot={ndk}",
                    "-Wl,--threads=1,--gc-sections,-z,now,-z,relro,--hash-style=sysv,-s",
                    "-I", dest, SOURCE, *extra, clang / "lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a",
                    f"-L{libs}", "-lmediandk", "-lc", "-o", binary], check=True)
    return binary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "out", "dest"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--binder-pool", action="store_true", help="start platform Binder callbacks")
    parser.add_argument("--hantro-idr", action="store_true", help="compare the 640x480 Hantro fixture")
    parser.add_argument("--gles", action="store_true", help="render the verified IDR on the stock Mali-400")
    args = parser.parse_args()
    print(build(args.aosp.resolve(), args.out.resolve(), args.dest.resolve(), args.binder_pool, args.hantro_idr, args.gles))
