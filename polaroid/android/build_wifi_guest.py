#!/usr/bin/env python3
"""Stage an opt-in hwsim AP and single-lease responder for a disposable ARM QEMU system."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


BASE = Path(__file__).resolve().parents[1]
SOURCE = BASE / "ram/wifi_guest"
WIFI = BASE / "ram/wifi"
NAME = "mid4x10-vm-"


def host_tests():
    with tempfile.TemporaryDirectory() as temp:
        for name in ("lease_test", "peer_client_test", "peer_media_test"):
            binary = Path(temp) / name
            subprocess.run(["cc", "-D_GNU_SOURCE", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            SOURCE / (name + ".c"), "-o", binary], check=True)
            subprocess.run([binary], check=True)


def build(aosp, product, out):
    if out.is_symlink():
        raise ValueError("Output must be a new directory")
    aosp, product, out = aosp.resolve(), product.resolve(), out.resolve()
    if product.parts[-3:] != ("target", "product", "mid4x10"):
        raise ValueError("Expected OUT_DIR/target/product/mid4x10")
    tree = product.parents[2]
    if any(out.is_relative_to(root) for root in (BASE.parent, aosp, tree)):
        raise ValueError("Use a new private directory outside the sources and product output")
    out.mkdir(mode=0o700)
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948"
    obj = tree / "soong/.intermediates/bionic/libc"

    def crt(name):
        return obj / name / "android_arm_armv7-a-neon_cortex-a7" / (name + ".o")

    headers = ("include", "kernel/uapi", "kernel/uapi/asm-arm", "kernel/android/uapi")
    flags = [clang / "bin/clang", "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
             "-mthumb", "-Os", "-fPIE", "-D_GNU_SOURCE", "-std=c11", "-Wall", "-Wextra", "-Werror",
             "-nostdlibinc", *[arg for h in headers for arg in ("-isystem", aosp / "bionic/libc" / h)]]
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        guard = work / "guard.o"
        subprocess.run([*flags, "-c", SOURCE / "guard.c", "-o", guard], check=True)
        subprocess.run([*flags, "-pie", "-nostdlib", "-fuse-ld=lld", "-Wl,-z,now,-z,relro",
                        crt("crtbegin_dynamic"), SOURCE / "lease.c", guard,
                        clang / "lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a",
                        product / "system/lib/bootstrap/libc.so", crt("crtend_android"),
                        "-o", work / "lease"], check=True)
        # Reuse the standalone nl80211 build. Link the same mandatory guard into the AP.
        subprocess.run(["bash", WIFI / "build.sh", aosp, tree, product], cwd=work, check=True,
                       env=dict(os.environ, EXTRALIBS="../../guard.o"))
        ap = work / "src/wpa_supplicant/wpa_supplicant"
        for binary in (ap, work / "lease"):
            symbols = subprocess.check_output([clang / "bin/llvm-nm", binary])
            if b" require_vm\n" not in symbols:
                raise ValueError("Missing VM guard")
        hw = out / "system/vendor/bin/hw"
        config = out / "system/vendor/etc/wifi"
        init = out / "system/vendor/etc/init"
        system = out / "system/etc"
        for path in (hw, config, init, system / "init"):
            path.mkdir(parents=True)
        shutil.copy(ap, hw / (NAME + "ap"))
        shutil.copy(work / "lease", hw / (NAME + "lease"))
        shutil.copyfile(WIFI / "ap.conf", config / (NAME + "ap.conf"))
        sta = (BASE / "android/mid4x10/wpa_supplicant.conf").read_bytes()
        if b"freq_list=" in sta or b"network=" in sta:
            raise ValueError("Unexpected station configuration")
        (config / "wpa_supplicant.conf").write_bytes(sta.rstrip() + b"\n\nfreq_list=2412\n")
        for filename in ("ap.rc", "lease.rc"):
            shutil.copyfile(SOURCE / (NAME + filename), init / (NAME + filename))
        shutil.copyfile(SOURCE / (NAME + "join.sh"), system / (NAME + "join.sh"))
        shutil.copyfile(SOURCE / (NAME + "join.rc"), system / "init" / (NAME + "join.rc"))
        for path in out.rglob("*"):
            path.chmod(0o755 if path.is_dir() or path.parent == hw else 0o644)
        # Write the enable marker only after the entire private fixture was staged.
        marker = config / (NAME + "hwsim")
        marker.write_bytes(b"mid4x10-disposable-hwsim-v1\n")
        marker.chmod(0o644)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--host-only", action="store_true", help="run packet tests without AOSP")
    mode.add_argument("--isolated-hwsim", action="store_true", help="stage files only for a fresh isolated VM")
    for key in ("aosp", "product", "out"):
        parser.add_argument(key, type=Path, nargs="?")
    args = parser.parse_args()
    paths = args.aosp, args.product, args.out
    if (args.host_only and any(paths)) or (args.isolated_hwsim and not all(paths)):
        parser.error("provide either --host-only or --isolated-hwsim AOSP PRODUCT OUT")
    try:
        host_tests()
        if args.isolated_hwsim:
            build(*paths)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
