#!/usr/bin/env python3
"""Build a QEMU-only HCI client or persistent controller against an existing Android 17 ARM product."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


SOURCE = Path(__file__).resolve().parents[1] / "ram/hci_vm"
NAME = "mid4x10-vm-hci"


def host_test(controller=False):
    with tempfile.TemporaryDirectory() as work:
        name = "controller_test.c" if controller else "peer_test.cpp"
        compiler = ["cc", "-std=gnu11"] if controller else ["c++", "-std=c++20"]
        binary = Path(work) / "test"
        subprocess.run([*compiler, "-Wall", "-Wextra", "-Werror",
                        SOURCE / name, "-o", binary], check=True)
        subprocess.run([binary], check=True, timeout=10)


def build(aosp, product, out, *, controller=False, ble_advertisement=False, h5=False):
    if h5 and controller:
        raise ValueError("--h5 is only available for the AIDL client")
    if ble_advertisement and not controller:
        raise ValueError("--ble-advertisement requires --controller")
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
    compiler = "clang" if controller else "clang++"
    source = "controller.c" if controller else "probe.cpp"
    options = ["-std=gnu11"] if controller else [
        "-std=c++20", "-nostdinc++", "-fno-exceptions", "-fno-rtti",
        "-DBINDER_STABILITY_SUPPORT", "-isystem", clang / "include/c++/v1", "-isystem", aidl / "gen/include"]
    if controller:
        libs = ("lib/liblog", "lib/bootstrap/libc")
    if h5:
        options.append("-DMID4X10_H5")
    subprocess.run([
        clang / "bin" / compiler, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
        "-mthumb", "-fPIE", "-pie", "-Oz", *options, "-nostdlib", "-nostdlibinc", "-fuse-ld=lld", "-D_GNU_SOURCE", "-DANDROID",
        "-D__ANDROID_VENDOR__", "-Wall", "-Wextra", "-Werror",
        *[arg for path in headers for arg in ("-isystem", aosp / path)],
        "-Wl,--dynamic-linker=/system/bin/linker",
        "-Wl,-z,now", "-Wl,-z,relro", crt("crtbegin_dynamic"), SOURCE / source,
        *[system / (lib + ".so") for lib in libs], crt("crtend_android"), "-o", out / NAME
    ], check=True)
    rc = (SOURCE / ("controller.rc" if controller else NAME + ".rc")).read_bytes()
    if ble_advertisement:
        service = b"service vendor.mid4x10-vm-hci /vendor/bin/hw/mid4x10-vm-hci\n"
        if rc.count(service) != 1:
            raise ValueError("Unexpected controller service")
        rc = rc.replace(service, service[:-1] + b" --ble176\n")
    (out / (NAME + ".rc")).write_bytes(rc)
    if not h5:
        for name in ("hci.te", "file_contexts", "ueventd.rc"):
            shutil.copyfile(SOURCE / name, out / name)
    feature = "android.hardware.bluetooth_le.xml" if controller else "mid4x10-vm-no-bluetooth.xml"
    directory = system / "vendor/etc/permissions" if controller else SOURCE
    shutil.copyfile(directory / feature, out / feature)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--h5", action="store_true", help="build the AIDL client for an external H5 peer")
    parser.add_argument("--controller", action="store_true", help="keep VHCI alive for the framework")
    parser.add_argument("--ble-advertisement", action="store_true", help="one synthetic BLE report per scan enable")
    parser.add_argument("--host-only", action="store_true", help="test peer without an AOSP checkout")
    for key in ("aosp", "product", "out"):
        parser.add_argument(key, type=Path, nargs="?")
    args = parser.parse_args()
    if args.h5 and (args.controller or args.host_only):
        parser.error("--h5 requires an Android client build without --controller or --host-only")
    if args.ble_advertisement and not args.controller:
        parser.error("--ble-advertisement requires --controller")
    paths = (args.aosp, args.product, args.out)
    if (args.host_only and any(paths)) or (not args.host_only and not all(paths)):
        parser.error("provide either --host-only or AOSP PRODUCT OUT")
    if not args.h5:
        host_test(args.controller)
    if not args.host_only:
        build(*(path.resolve() for path in paths), controller=args.controller,
              ble_advertisement=args.ble_advertisement, h5=args.h5)
