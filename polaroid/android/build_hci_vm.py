#!/usr/bin/env python3
"""Build a QEMU-only Binder HCI client against an existing Android 17 ARM product."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


SOURCE = Path(__file__).resolve().parents[1] / "ram/hci_vm"
NAME = "mid4x10-vm-hci"


def host_test():
    with tempfile.TemporaryDirectory() as work:
        binary = Path(work) / "peer_test"
        subprocess.run(["c++", "-std=c++20", "-Wall", "-Wextra", "-Werror",
                        SOURCE / "peer_test.cpp", "-o", binary], check=True)
        subprocess.run([binary], check=True, timeout=10)


def build(aosp, product, out):
    if any(out.is_relative_to(tree) for tree in (SOURCE.parents[2], aosp, product.parents[2])):
        raise ValueError("Choose a new directory outside the sources and product output")
    out.mkdir()
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948"
    obj = product.parents[2] / "soong/.intermediates"
    aidl = obj / "hardware/interfaces/bluetooth/aidl/android.hardware.bluetooth-V1-ndk-source"
    system = product / "system"

    def crt(name):
        return obj / "bionic/libc" / name / "android_arm_armv7-a-neon_cortex-a7" / (name + ".o")

    headers = ("bionic/libc/include", "bionic/libc/kernel/uapi", "bionic/libc/kernel/uapi/asm-arm",
               "bionic/libc/kernel/android/uapi", "frameworks/native/libs/binder/ndk/include_cpp",
               "frameworks/native/libs/binder/ndk/include_platform",
               "frameworks/native/libs/binder/ndk/include_ndk", "system/logging/liblog/include")
    libs = ("vendor/lib/android.hardware.bluetooth-V1-ndk", "vendor/lib/libc++",
            "lib/libbinder_ndk", "lib/liblog", "lib/bootstrap/libm", "lib/bootstrap/libc")
    subprocess.run([
        clang / "bin/clang++", "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
        "-mthumb", "-fPIE", "-pie", "-Oz", "-std=c++20", "-nostdinc++", "-fno-exceptions",
        "-fno-rtti", "-nostdlib", "-nostdlibinc", "-fuse-ld=lld", "-D_GNU_SOURCE", "-DANDROID",
        "-D__ANDROID_VENDOR__", "-DBINDER_STABILITY_SUPPORT", "-Wall", "-Wextra", "-Werror",
        "-isystem", clang / "include/c++/v1",
        *[arg for path in headers for arg in ("-isystem", aosp / path)],
        "-isystem", aidl / "gen/include", "-Wl,--dynamic-linker=/system/bin/linker",
        "-Wl,-z,now", "-Wl,-z,relro", crt("crtbegin_dynamic"), SOURCE / "probe.cpp",
        *[system / (lib + ".so") for lib in libs], crt("crtend_android"), "-o", out / NAME
    ], check=True)
    for name in (NAME + ".rc", "hci.te", "file_contexts", "ueventd.rc", "mid4x10-vm-no-bluetooth.xml"):
        shutil.copyfile(SOURCE / name, out / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-only", action="store_true", help="test peer without an AOSP checkout")
    for key in ("aosp", "product", "out"):
        parser.add_argument(key, type=Path, nargs="?")
    args = parser.parse_args()
    paths = (args.aosp, args.product, args.out)
    if (args.host_only and any(paths)) or (not args.host_only and not all(paths)):
        parser.error("provide either --host-only or AOSP PRODUCT OUT")
    host_test()
    if not args.host_only:
        build(*(path.resolve() for path in paths))
