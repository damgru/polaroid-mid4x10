#!/usr/bin/env python3
"""Exercise the product's IDLETIMER rules in a private, diskless ARM VM."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from bionic_smoke import bootstrap_files
from build import build


def guest(aosp, product, tmp):
    bootstrap_files(product, tmp)
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948"
    libc = aosp / "bionic/libc"
    crt = libc / "arch-common/bionic"
    includes = ("include", "kernel/uapi", "kernel/uapi/asm-arm", "kernel/android/uapi")
    subprocess.run([clang / "bin/clang", "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
                    "-marm", "-fPIE", "-Os", "-Wall", "-Wextra", "-Werror", "-D_GNU_SOURCE",
                    "-nostdlibinc", "-I", libc, *[arg for h in includes for arg in ("-isystem", libc / h)],
                    "-nostdlib", "-pie", "-fuse-ld=lld", "-Wl,-z,now,-z,relro", crt / "crtbegin.c",
                    Path(__file__).with_name("idletimer.c"), tmp / "libc.so",
                    clang / "lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a",
                    crt / "crtend.S", "-o", tmp / "probe"], check=True)
    system = product / "system"
    extra = [(d, 0o40755, b"") for d in ("system", "system/bin", "system/lib", "system/etc", "linkerconfig")]
    extra += [("linkerconfig/ld.config.txt", 0o100644,
               b"dir.probe = /system/bin\n[probe]\nnamespace.default.isolated = true\n"
               b"namespace.default.search.paths = /system/lib\n"),
              ("idletimer-guest", 0o100400, b"1")]
    for name in ("bin/linker", "bin/probe", "lib/libc.so", "lib/libdl.so"):
        extra.append(("system/" + name, 0o100755, (tmp / Path(name).name).read_bytes()))
    for name, source in (("bin/iptables", "bin/iptables"), ("lib/libm.so", "lib/bootstrap/libm.so"),
                         ("lib/libc++.so", "lib/libc++.so")):
        extra.append(("system/" + name, 0o100755, (system / source).read_bytes()))
    return build(thumb=True, first_stage=True, extra=extra)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "product", "zimage"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if not os.geteuid():
        parser.error("Use an unprivileged user")
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        archive = tmp / "initramfs.gz"
        archive.write_bytes(guest(args.aosp, args.product, tmp))
        result = subprocess.run(["qemu-system-arm", "-nodefaults", "-nic", "none", "-nographic",
                                 "-no-reboot", "-serial", "stdio", "-accel", "tcg", "-machine", "virt,highmem=off",
                                 "-cpu", "cortex-a7", "-smp", "1", "-m", "256", "-kernel", args.zimage,
                                 "-initrd", archive, "-append", "console=ttyAMA0 panic=1 loglevel=4"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=90)
    lines = result.stdout.splitlines()
    for line in lines:
        print(line.decode(errors="replace"))
    if (result.returncode or lines.count(b"IDLETIMER PASS") != 1
            or lines.count(b"MIDB147PCE51: Android child exited cleanly") != 1
            or any(error in result.stdout for error in (b"Kernel panic", b"WARNING:", b"BUG:"))):
        raise SystemExit("IDLETIMER guest did not pass")


if __name__ == "__main__":
    main()
