#!/usr/bin/env python3
"""Exercise the local AOSP ARM runtime in QEMU. No runtime blobs are distributed."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import zipfile

from smoke import smoke


def runtime_files(aosp, tmp):
    apex = aosp / "prebuilts/runtime/mainline/runtime/apex/com.android.runtime-arm.apex"
    image = tmp / "runtime.img"
    with zipfile.ZipFile(apex) as package:
        image.write_bytes(package.read("apex_payload.img"))
    for source in ("bin/linker", "lib/bionic/libc.so", "lib/bionic/libdl.so"):
        name = Path(source).name
        subprocess.run(["debugfs", "-R", f"dump /{source} {name}", image],
                       cwd=tmp, check=True, stderr=subprocess.PIPE)
        if not (tmp / name).is_file():
            raise SystemExit(f"Cannot extract {source}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("--first-stage", action="store_true", help="check early Android mounts")
    args = parser.parse_args()
    clang = args.aosp / "prebuilts/clang/host/linux-x86/clang-r584948/bin/clang"
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        runtime_files(args.aosp, tmp)
        subprocess.run([clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
                        "-mthumb", "-fPIE", "-pie", "-nostdlib", "-fuse-ld=lld",
                        "-Wl,--dynamic-linker=/system/bin/linker", "-Oz",
                        Path(__file__).with_name("bionic_probe.c"), tmp / "libc.so",
                        "-o", tmp / "probe"], check=True)
        extra = [(d, 0o40755, b"") for d in ("system", "system/bin", "system/lib", "linkerconfig")]
        extra.append(("linkerconfig/ld.config.txt", 0o100644,
                      b"dir.probe = /system/bin\n[probe]\n"
                      b"namespace.default.isolated = true\n"
                      b"namespace.default.search.paths = /system/lib\n"))
        for name in ("bin/probe", "bin/linker", "lib/libc.so", "lib/libdl.so"):
            extra.append(("system/" + name, 0o100755, (tmp / Path(name).name).read_bytes()))
        log = smoke(args.kernel, True, memory=512, thumb=True, extra=extra,
                    first_stage=args.first_stage)
        if b"WARNING: linker:" in log or b"linker: Warning:" in log:
            raise SystemExit(f"Linker warning: {log[-1200:]!r}")
        for marker in (b"Bionic ARM child ready", b"Android child exited cleanly"):
            if marker not in log:
                raise SystemExit(f"Missing {marker!r}: {log[-1200:]!r}")
            print(marker.decode())


if __name__ == "__main__":
    main()
