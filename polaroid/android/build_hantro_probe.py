#!/usr/bin/env python3
"""Build a standalone ARM32 Hantro client for the RK3126 lab kernel."""
import argparse
from itertools import accumulate
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ram.h264_frame import idr, predicted


def build(aosp, product, dest, *, pair=False, predict=False, chain=False):
    if sum((pair, predict, chain)) > 1:
        raise ValueError("choose one H.264 sequence")
    dest = dest.resolve()
    if any(dest.is_relative_to(path.resolve()) for path in (aosp, product, ROOT.parent)):
        raise ValueError("Use a new private destination outside the checkout and Android trees")
    dest.mkdir(mode=0o700)
    pictures = [idr()]
    definitions = ""
    if pair:
        pictures.append(idr(1))
        definitions += "#define VIDEO_PAIR 1\n"
    if predict or chain:
        definitions += "#define VIDEO_PREDICT 1\n"
        pictures.extend(predicted(i) for i in range(1, 32 if chain else 2))
    if chain:
        definitions += "#define VIDEO_CHAIN 1\n"
    (dest / "idr.bin").write_bytes(b"".join(pictures))
    offsets = ", ".join(map(str, accumulate(map(len, pictures), initial=0)))
    definitions += f"static const unsigned offsets[] = {{{offsets}}};\n"
    (dest / "idr.h").write_text(definitions + "extern const unsigned char idr[];\n")
    (dest / "idr.S").write_text('.section .rodata\n.balign 16\n.global idr\n.hidden idr\n'
                                'idr:\n.incbin "idr.bin"\n.section .note.GNU-stack,"",%progbits\n')
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948b/bin/clang"
    libc = aosp / "bionic/libc"
    headers = ("include", "kernel/uapi/asm-arm", "kernel/uapi", "kernel/android/uapi")
    binary = dest / "hantro_probe"
    subprocess.run([clang.resolve(), "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
                    "-mthumb", "-Oz", "-Wall", "-Wextra", "-Werror", "-fPIE", "-pie", "-nostdlib",
                    "-nostdlibinc", "-fuse-ld=lld", "-Wl,--threads=1,-z,now,-z,relro,-s",
                    "-Wl,--dynamic-linker=/system/bin/linker", "-DHANTRO_LAB", "-I", dest,
                    *[f"-isystem{libc.resolve() / path}" for path in headers],
                    ROOT / "ram/video_probe.c", "idr.S", product.resolve() / "system/lib/bootstrap/libc.so",
                    "-o", binary], cwd=dest, check=True)
    return binary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "product", "dest"):
        parser.add_argument(name, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--chain", action="store_true", help="rotate two buffers across 32 pictures")
    mode.add_argument("--predict", action="store_true", help="retain the IDR for a P picture")
    mode.add_argument("--pair", action="store_true",
                        help="decode two distinct IDRs using the same request and DMA-BUF")
    args = parser.parse_args()
    print(build(args.aosp, args.product, args.dest, pair=args.pair, predict=args.predict, chain=args.chain))
