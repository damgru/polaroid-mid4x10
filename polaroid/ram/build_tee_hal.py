#!/usr/bin/env python3
"""Build a diskless KeyMint client using the VM product's existing Rust libraries."""
import argparse
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parent


def rust_dirs(out, hal):
    # Reuse the vendor ARM32 dependency paths recorded by Soong. Do not
    # execute Ninja statements or link the VM's nonsecure implementations.
    relative = str(hal.relative_to(out))
    for shard in sorted((out / "soong").glob("build.polaroid_mid4x10_vm.*.ninja")):
        hits = subprocess.run(["grep", "-F", "--", "--extern kmr_hal_nonsecure=", shard],
                              stdout=subprocess.PIPE, text=True)
        if hits.returncode not in (0, 1):
            hits.check_returncode()
        for line in hits.stdout.splitlines():
            if "libFlags = " not in line or relative not in line:
                continue
            dirs = []
            for part in re.findall(r"-L (\S+)", line):
                if "/soong/.intermediates/" not in part or "nonsecure" in part:
                    continue
                path = (out / "soong/.intermediates" / part.split("/soong/.intermediates/", 1)[1]).resolve()
                if path.is_relative_to(out) and path.is_dir():
                    dirs.append(path)
            if hal.parent in dirs:
                return dirs
    raise ValueError("Missing VM KeyMint ARM32 vendor Rust dependencies")


def build(aosp, out, dest, registry=False):
    if any(dest.is_relative_to(root) for root in (ROOT.parents[1], aosp, out)):
        raise ValueError("Use a new private output directory outside both trees")
    base = out / "soong/.intermediates"
    product = out / "target/product/mid4x10"
    rust = aosp / "prebuilts/rust-toolchain/linux-x86/1.93.1/bin/rustc"
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948b/bin/clang"
    libc = aosp / "bionic/libc"
    includes = ("include", "kernel/uapi/asm-arm", "kernel/uapi", "kernel/android/uapi")
    variant = "android_vendor_arm_armv7-a-neon_cortex-a7_rlib"
    hal = base / "system/keymint/hal/libkmr_hal" / (variant + "_rlib-std_apex10000") / "libkmr_hal.rlib"
    std = base / "prebuilts/rust-toolchain/linux-x86/libstd" / (variant + "_apex10000") / "libstd.rlib"
    dirs = rust_dirs(out, hal)
    dest.mkdir(mode=0o700)
    archive = dest / "libhal_client.a"
    so = dest / "libhal_check.so"
    subprocess.run([rust, "-Zforce-unstable-if-unmarked", "--edition=2021", "--crate-type=staticlib",
                    "-Crelocation-model=pic", "--target=armv7-linux-androideabi", "--sysroot=/dev/null",
                    *(["--cfg", "registry"] if registry else []),
                    "-Cpanic=abort", "-Copt-level=1", "-Ccodegen-units=1", ROOT / "hal_client.rs",
                    "--extern", f"kmr_hal={hal}", "--extern", f"std={std}",
                    *[f"-L{s}" for s in dirs], "-o", archive], check=True, cwd=dest)
    bridge = dest / "hal_ipc.o"
    headers = ("frameworks/native/libs/binder/include", "frameworks/native/libs/binder/ndk/include_ndk",
               "frameworks/native/libs/binder/ndk/include_platform", "system/core/libutils/include",
               "system/core/libcutils/include", "system/logging/liblog/include", "system/libbase/include",
               clang.parents[1] / "android_libc++/platform/arm/include/c++/v1", clang.parents[1] / "include/c++/v1")
    subprocess.run([clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7", "-mthumb",
                    "-std=c++20", "-nostdlibinc", "-nostdinc++", "-fno-exceptions", "-fno-rtti",
                    "-Oz", "-fPIC", *[f"-isystem{aosp / s}" for s in headers],
                    *[f"-isystem{libc / s}" for s in includes],
                    "-c", ROOT / "hal_ipc.cpp", "-o", bridge], check=True, cwd=dest)
    exports = dest / "exports.map"
    optional = "hal_register; hal_lookup; hal_discover; hal_entropy; hal_agreement; hal_modules; hal_protector; hal_wifi_mac;" if registry else ""
    exports.write_text("{ global: hal_check; hal_ipc; hal_early; " + optional + " local: *; };\n")
    subprocess.run([clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7", "-mthumb",
                    "-Oz", "-fPIC", "-shared", "-nostdlib", "-nostdlibinc", "-fuse-ld=lld",
                    *[f"-isystem{libc / s}" for s in includes],
                    "-Wl,--threads=1,--gc-sections,-z,defs,-z,relro,-z,now,-soname,libhal_check.so,-u,hal_check,-s",
                    f"-Wl,--version-script={exports}", ROOT / "hal_exchange.c", bridge, archive,
                    clang.parents[1] / "lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a",
                    "-Wl,--as-needed",
                    f"-L{product}/system/lib", f"-L{product}/apex/com.android.runtime/lib/bionic",
                    "-lbinder_ndk", "-lbinder", "-lutils", "-lc++", "-llog", "-lc", "-ldl", "-lm", "-o", so], check=True, cwd=dest)
    print(so)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "out", "dest"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--registry", action="store_true", help="include QEMU servicemanager probes")
    args = parser.parse_args()
    build(args.aosp.resolve(), args.out.resolve(), args.dest.resolve(), args.registry)
