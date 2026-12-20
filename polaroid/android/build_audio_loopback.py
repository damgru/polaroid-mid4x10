#!/usr/bin/env python3
"""Build a QEMU-only AudioTrack or AudioRecord probe and test its stereo detector and startup gate."""
import argparse
from pathlib import Path
import subprocess
import tempfile


SOURCE = Path(__file__).resolve().parents[1] / "ram/audio_loopback"
NAME = "mid4x10-audio-test"


def host_tests():
    with tempfile.TemporaryDirectory() as directory:
        for name in ("tone_test", "gate_test", "capture_test", "sequence_test", "drain_test",
                     "record_ready_test"):
            binary = Path(directory) / name
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            SOURCE / (name + ".c"), "-lm", "-o", binary], check=True)
            subprocess.run([binary], check=True)


def service_config(record):
    text = (SOURCE / (NAME + ".rc")).read_text()
    if not record:
        return text
    # The audio service can be published before PackageManager grants
    # default permissions on first boot. Leave the output trigger alone.
    start = "service mid4x10-audio-play /system/bin/mid4x10-audio-play\n"
    early = "on property:init.svc.bootanim=running && property:init.svc.audioserver=running\n"
    if text.count(start) != 1 or text.count(early) != 1:
        raise ValueError("unexpected loopback service configuration")
    text = text.replace(early, "on property:sys.boot_completed=1\n")
    return text.replace(start, start.rstrip() + " vm-record\n")


def build(aosp, product, out, *, indexed=False, positions=False, record=False):
    if record and (indexed or positions):
        raise ValueError("record is a separate indexed input experiment")
    if any(out.is_relative_to(tree) for tree in (SOURCE.parents[2], aosp, product.parents[2])):
        raise ValueError("Choose a new directory outside the sources and product output")
    out.mkdir()
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948/bin/clang"
    obj = product.parents[2] / "soong/.intermediates/bionic/libc"

    def crt(name):
        return obj / name / "android_arm_armv7-a-neon_cortex-a7" / (name + ".o")

    headers = ("bionic/libc/include", "bionic/libc/kernel/uapi", "bionic/libc/kernel/uapi/asm-arm",
               "bionic/libc/kernel/android/uapi", "frameworks/av/media/libaaudio/include",
               "frameworks/native/libs/binder/ndk/include_platform",
               "frameworks/native/libs/binder/ndk/include_ndk", "system/logging/liblog/include",
               "external/tinyalsa/include")
    libs = ("libaaudio", "libbinder_ndk", "libtinyalsa", "liblog", "bootstrap/libm", "bootstrap/libc")
    source = SOURCE / ("record.c" if record else "probe.c")
    flags = [clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7", "-mthumb",
                    "-fPIE", "-pie", "-Oz", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                    "-fuse-ld=lld", "-nostdlib", "-nostdlibinc", "-D_GNU_SOURCE", "-DANDROID",
                    *[arg for path in headers for arg in ("-isystem", aosp / path)],
                    "-Wl,--dynamic-linker=/system/bin/linker", "-Wl,-z,now", "-Wl,-z,relro",
                    crt("crtbegin_dynamic"), source,
                    *[product / "system/lib" / (lib + ".so") for lib in libs],
                    crt("crtend_android")]
    if indexed or positions:
        flags.append("-DINDEXED_AUDIO")
    subprocess.run([*flags, "-o", out / NAME], check=True)
    if positions:
        flags.append("-DAUDIO_POSITIONS")
    subprocess.run([*flags, "-DPLAYBACK", "-o", out / "mid4x10-audio-play"], check=True)
    (out / (NAME + ".rc")).write_text(service_config(record))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-only", action="store_true", help="run native tests without an AOSP checkout")
    parser.add_argument("--indexed", action="store_true", help="encode and measure 100 numbered stereo blocks")
    parser.add_argument("--positions", action="store_true",
                        help="encode indexed stereo and log monotonic timestamps around requestStop")
    parser.add_argument("--record", action="store_true",
                        help="reverse the loopback path to test indexed AudioRecord input in QEMU")
    for key in ("aosp", "product", "out"):
        parser.add_argument(key, type=Path, nargs="?")
    args = parser.parse_args()
    if args.record and (args.indexed or args.positions):
        parser.error("--record cannot be combined with output options")
    paths = (args.aosp, args.product, args.out)
    if (args.host_only and any(paths)) or (not args.host_only and not all(paths)):
        parser.error("provide either --host-only or AOSP PRODUCT OUT")
    host_tests()
    if not args.host_only:
        build(*(path.resolve() for path in paths), indexed=args.indexed, positions=args.positions,
              record=args.record)
