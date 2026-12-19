#!/usr/bin/env python3
"""Exercise private stock libraries in an isolated ARM guest with the stock linker."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

from mesa_files import dependencies
from build import build
from smoke import smoke, run_guest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from recover_stock_apps import SYSTEM_BYTES, debugfs
from stock_elf import LIBRARIES
from stock_rehearsal import rehearsal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("aosp", "kernel", "image"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--rehearse", type=Path, nargs=3, metavar=("CAPTURES", "REFERENCE", "DTB"),
                        help="mount a disposable read-only stock system at the original sector offset")
    args = parser.parse_args()
    if not args.image.is_file() or args.image.stat().st_size != SYSTEM_BYTES:
        parser.error("expected a local 2 GiB system file")
    clang = args.aosp / "prebuilts/clang/host/linux-x86/clang-r584948/bin/clang"
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        extra = [(d, 0o40755, b"") for d in ("system", "system/bin", "system/lib")]
        linker = debugfs(args.image, "cat /bin/linker")
        if not linker.startswith(b"\x7fELF\x01\x01"):
            parser.error("missing stock linker")
        extra.append(("system/bin/linker", 0o100755, linker))
        expected = {Path(spec.path).name: spec.result_digest for spec in LIBRARIES}
        direct = [*expected, "libutils.so", "libstdc++.so", "libc.so"]
        pending = set(direct)
        seen = set()
        while pending:
            name = min(pending)
            pending.remove(name)
            seen.add(name)
            lib = tmp / name
            data = debugfs(args.image, "cat /lib/" + name)
            if name in expected and hashlib.sha256(data).hexdigest() != expected[name]:
                parser.error(f"unexpected reconstruction of {name}")
            lib.write_bytes(data)
            pending.update(set(dependencies(lib)) - seen)
            extra.append(("system/lib/" + name, 0o100755, data))
        flags = [clang, "--target=armv7a-linux-androideabi22", "-mcpu=cortex-a7",
                 "-mthumb", "-fPIE", "-Oz", "-Wall", "-Wextra", "-Werror"]
        subprocess.run([*flags, "-fno-sized-deallocation", "-fno-exceptions", "-fno-rtti", "-Wno-unused-private-field",
                        "-c", Path(__file__).with_name("stock_pac.cpp"), "-o", tmp / "pac.o"], check=True)
        subprocess.run([*flags, "-pie", "-nostdlib", "-fuse-ld=lld",
                        "-Wl,--hash-style=sysv,--dynamic-linker=/system/bin/linker",
                        Path(__file__).with_name("stock_probe.c"), tmp / "pac.o",
                        *(tmp / name for name in direct), "-o", tmp / "probe"], check=True)
        probe = (tmp / "probe").read_bytes()
        print(f"Testing {len(seen)} stock libraries")
        if args.rehearse:
            # Only the probe enters the ramdisk. The linker and all libraries must come from ext4.
            files = [("system", 0o40755, b""), ("stock-test", 0o100755, probe)]
            payload = build(thumb=True, extra=files, first_stage=True, stock_disk=True)
            with rehearsal(args.image, *args.rehearse) as (disk, parts):
                log = run_guest(args.kernel, payload, 512, "rdinit=/init " + parts, system_disk=disk)
            if (b"Stock system mounted read-only at sector 614400" not in log or
                    b"reboot: Restarting system" not in log or b"Kernel panic" in log):
                raise SystemExit(f"Stock mount or reboot failed: {log[-750:]!r}")
            print("Read-only ext4 stock mount and reboot verified")
        else:
            extra.append(("system/bin/probe", 0o100755, probe))
            log = smoke(args.kernel, True, memory=512, thumb=True, extra=extra, first_stage=True)
        for marker in (b"Stock DNS-SD name verified", b"Stock PAC V8 routes verified",
                       b"Stock AAC stereo ADTS frames verified", b"Android child exited cleanly"):
            if marker not in log:
                raise SystemExit(f"Missing {marker!r}: {log[-750:]!r}")
            print(marker.decode())


if __name__ == "__main__":
    main()
