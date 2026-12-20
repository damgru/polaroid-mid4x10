#!/usr/bin/env python3
"""Link the port's AOSP decoder against API 22 stubs for a stock RAM test."""
import argparse
from pathlib import Path
import re
import subprocess
import zlib

if __package__:
    from .build_codec_probe import fixture
else:
    from build_codec_probe import fixture

ROOT = Path(__file__).resolve().parents[1]


def motion(width, height, nv12=False):
    """Two seconds of moving test patterns with one slice per picture."""
    ffmpeg = ["ffmpeg", "-v", "error", "-xerror", "-threads", "1"]
    stream = subprocess.check_output([
        *ffmpeg, "-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate=30:duration=2",
        "-c:v", "libx264", "-threads", "1", "-profile:v", "baseline", "-crf", "23",
        "-x264-params", "aud=1:scenecut=0:keyint=90:slices=1:ref=1", "-f", "h264", "pipe:1"])
    units = [u for u in re.split(b"\x00{2,}\x01", stream)[1:] if u and (u[0] & 31) in (7, 8, 5, 1)]
    if [u[0] & 31 for u in units] != [7, 8, 5] + [1] * 59:
        raise ValueError("Unexpected Baseline access units")
    chunks = [b"\0\0\0\1" + u for u in units]
    chunks[:3] = [b"".join(chunks[:3])]
    raw = subprocess.run([*ffmpeg, "-f", "h264", "-i", "pipe:0", "-pix_fmt", "nv12" if nv12 else "yuv420p",
                          "-threads", "1", "-f", "rawvideo", "pipe:1"], input=b"".join(chunks),
                         stdout=subprocess.PIPE, check=True).stdout
    size = width * height * 3 // 2
    if len(raw) != 60 * size:
        raise ValueError("Incomplete host reference")
    sums = [zlib.crc32(raw[i:i + size]) for i in range(0, len(raw), size)]
    return chunks, sums


def header(assets):
    chunks = [assets["frame" + str(i)] for i in range(4)]
    chunks[0] = assets["sps"] + assets["pps"] + chunks[0]
    return frame_table(chunks)


def frame_table(chunks):
    sizes = ", ".join(str(len(block)) for block in chunks)
    rows = ",\n".join("{" + ",".join(map(str, block)) + "}" for block in chunks)
    capacity = max(map(len, chunks)) + 64
    return (f"static const unsigned sizes[{len(chunks)}] = {{{sizes}}};\n"
            f"static uint8_t frames[{len(chunks)}][{capacity}] = {{\n{rows}\n}};\n")


def build(aosp, out, avc_out, dest, benchmark=None, cores=1, panel=False, nv12=False):
    if nv12 and (panel or not benchmark):
        raise ValueError("NV12 requires motion without RGB scaling")
    if panel and not benchmark:
        raise ValueError("Panel scaling requires a 16:9 motion clip")
    if any(dest.is_relative_to(path) for path in (aosp, ROOT.parent, out, avc_out)):
        raise ValueError("Choose a new private destination outside the source and build trees")
    dest.mkdir(mode=0o700)
    if benchmark:
        width, height = {"360p": (640, 360), "720p": (1280, 720)}[benchmark]
        chunks, sums = motion(width, height, nv12)
        data = "static const unsigned checks[] = {" + ",".join(map(str, sums)) + "};\n"
        data += f'enum {{ WIDTH = {width}, HEIGHT = {height}, COUNT = 60 }};\n'
        data += f'#define DIMENSIONS "{width}x{height}"\n' + frame_table(chunks)
    else:
        data = header(fixture())
    (dest / "frames.h").write_text(data)
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948b"
    avc = aosp / "external/libavc"
    ndk = out / "soong/ndk/sysroot"
    libs = ndk / "usr/lib/arm-linux-androideabi/22"
    yuv = (out / "soong/.intermediates/external/libyuv/libyuv"
           / "android_arm_armv7-a-neon_cortex-a7_static/libyuv.a")
    binary = dest / "stock_avc"
    subprocess.run([clang / "bin/clang", "--target=armv7a-linux-androideabi22", "-mcpu=cortex-a7",
                    "-mfpu=neon", "-mthumb", "-Oz", "-Wall", "-Wextra", "-Werror",
                    "-fPIE", "-pie", "-nostdlib", "-fuse-ld=lld", f"--sysroot={ndk}",
                    "-Wl,--threads=1,--gc-sections,-z,now,-z,relro,--hash-style=sysv,-s",
                    *(["-DMOTION", f"-DCORES={cores}"] if benchmark else []),
                    *(["-DNV12"] if nv12 else []),
                    "-I", dest, "-I", avc / "common", "-I", avc / "decoder",
                    ROOT / "ram/stock_avc.c", avc_out / "libavcdec.a",
                    *(["-DPANEL", "-I", aosp / "external/libyuv/include", yuv] if panel else []),
                    clang / "lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a",
                    f"-L{libs}", "-Wl,--as-needed", "-llog", "-lm", "-lz", "-lc",
                    "-o", binary], check=True)
    return binary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "out", "avc_out", "dest"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--motion", choices=("360p", "720p"))
    parser.add_argument("--cores", type=int, choices=(1, 2, 3), default=1)
    formats = parser.add_mutually_exclusive_group()
    formats.add_argument("--nv12", action="store_true", help="decode directly to NV12 in RAM")
    formats.add_argument("--panel", action="store_true", help="scale to a 1024x600 XRGB buffer in RAM")
    args = parser.parse_args()
    if (args.panel or args.nv12) and not args.motion:
        parser.error("--panel and --nv12 require --motion")
    if args.cores != 1 and not args.motion:
        parser.error("--cores requires --motion")
    print(build(args.aosp.resolve(), args.out.resolve(), args.avc_out.resolve(), args.dest.resolve(),
                args.motion, args.cores, args.panel, args.nv12))
