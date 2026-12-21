#!/usr/bin/env python3
"""Check Android 17 prng_seeder startup on a diskless ARM guest."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from . import rng_fault
    from .build import build
    from .mesa_files import dependencies
    from .smoke import run_guest
    from .system_disk import compile_probe
else:
    import rng_fault
    from build import build
    from mesa_files import dependencies
    from smoke import run_guest
    from system_disk import compile_probe

RC = Path(__file__).resolve().parents[1] / "android/mid4x10/mid4x10-prng.rc"
SERVICE = "service prng_seeder /system/bin/prng_seeder"
OPTIONS = ["user prng_seeder", "group prng_seeder", "stdio_to_kmsg",
           "socket prng_seeder stream+listen 0666 prng_seeder prng_seeder"]
RETRY = " --timeout-ms 5000 --retry-interval-ms 100"
FAILURE = b"prng_seeder: Hanging forever because setup failed: Timed out initializing conditioner"


def check_services(stock, board):
    def lines(text):
        return [s.strip() for s in text.splitlines() if s.strip() and not s.lstrip().startswith("#")]

    if lines(stock) != ["on early-init", "start prng_seeder", SERVICE, *OPTIONS]:
        raise ValueError("Review updated AOSP seeder service before overriding it")
    if lines(board) != [SERVICE + RETRY, "override", *OPTIONS]:
        raise ValueError("Unexpected seeder override")


def check_log(log, *, faults=False, crypto=False):
    if any(error in log for error in (b"seeder test failed", b"exec failed", b"Kernel panic",
                                      b"Unhandled fault", b"Internal error:", b"Android child failed",
                                      b"CANNOT LINK EXECUTABLE", b"panicked at", b"launch terminated")):
        raise ValueError("Guest or service failed")
    failed = [FAILURE, b"HWRNG read failed", b"No such device (os error 19)"]
    expected = [b"binderfs protocol 8 x3 ready", *failed, b"seeder trial 0 done",
                *failed, b"seeder trial 1 done", b"seeder trial 2 done", b"seeder trial 3 done",
                b"Android child exited cleanly", b"reboot: Restarting system"]
    if crypto:
        if not faults or log.count(b"MID4X10 RNG: seeder read ") != 6:
            raise ValueError("Expected six Crypto v1 reads")
        for trial in (2, 3):
            offset = expected.index(f"seeder trial {trial} done".encode())
            expected[offset:offset] = [rng_fault.READ] * 3
    if faults:
        expected.insert(1, rng_fault.PASS)
    if log.count(b"Hanging forever because setup failed") != 2:
        raise ValueError("Expected exactly two failed setups")
    pos = 0
    for marker in expected:
        at = log.find(marker, pos)
        if at < 0 or log.count(marker) != expected.count(marker):
            raise ValueError(f"Missing, duplicate or misplaced marker: {marker!r}")
        pos = at + len(marker)


def guest_files(system, module):
    exe = system / "bin/prng_seeder"
    if exe.is_symlink() or exe.read_bytes()[:6] != b"\x7fELF\x01\x01":
        raise ValueError("Expected a local 32-bit seeder")
    info = subprocess.check_output(["readelf", "-dW", exe], text=True)
    pending = re.findall(r"\(NEEDED\).*?\[(.*?)\]", info)
    for name in ("system", "system/lib", "system/bin", "linkerconfig"):
        yield name, 0o40755, b""
    yield ("linkerconfig/ld.config.txt", 0o100644,
           b"dir.probe = /system/bin\n[probe]\nnamespace.default.isolated = true\n"
           b"namespace.default.search.paths = /system/lib\n")
    seen = set()
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        if not re.fullmatch(r"[a-zA-Z0-9@._+-]+\.so", name):
            raise ValueError("Unexpected library name")
        seen.add(name)
        lib = system / "lib" / name
        if lib.is_symlink() and name in ("libc.so", "libm.so", "libdl.so"):
            lib = system / "lib/bootstrap" / name
        pending.extend(dependencies(lib))
        yield "system/lib/" + name, 0o100755, lib.read_bytes()
    yield "system/bin/prng_seeder", 0o100755, exe.read_bytes()
    yield "system/bin/linker", 0o100755, (system / "bin/bootstrap/linker").read_bytes()
    if module:
        yield "virtio-rng.ko", 0o100644, module.read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "product", "kernel", "module"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--rockchip-faults", nargs=2, type=Path, metavar=("BUILD", "DRIVER"),
                        help="also test Rockchip PM refusal and timeout in guest RAM")
    parser.add_argument("--crypto-v1-qemu", type=Path, help="use virtual Crypto v1 instead of virtio RNG")
    args = parser.parse_args()
    crypto = args.crypto_v1_qemu
    if crypto and not args.rockchip_faults:
        parser.error("--crypto-v1-qemu requires --rockchip-faults")
    system = args.product.resolve() / "system"
    check_services((system / "etc/init/prng_seeder.rc").read_text(), RC.read_text())
    extra = list(guest_files(system, None if crypto else args.module))
    flags = []
    if args.rockchip_faults:
        if rng_fault.needs_core(args.rockchip_faults[0], args.kernel, args.module):
            extra.append(("rng-core.ko", 0o100400, args.module.with_name("rng-core.ko").read_bytes()))
            flags.append("-DLOAD_RNG_CORE")
        extra.append(("rk_rng_fault.ko", 0o100400, rng_fault.build_fault(*args.rockchip_faults)))
        flags.append("-DRK_RNG_FAULT")
    if crypto:
        extra.append(("rk_rng_guest.ko", 0o100400, rng_fault.build_guest(*args.rockchip_faults)))
        flags.append("-DRK_RNG_GUEST")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "bin").mkdir()
        (root / "lib").symlink_to(system / "lib")
        _, wait, _, interval = RETRY.split()
        compile_probe(root, args.aosp, "probe", "seeder.c",
                      [*flags, "-Wall", "-Werror", f'-DWAIT_MS="{wait}"', f'-DRETRY_MS="{interval}"'])
        extra.append(("system/bin/probe", 0o100755, (root / "bin/probe").read_bytes()))
    data = build(thumb=True, extra=extra, first_stage=True)
    log = run_guest(args.kernel, data, 512, virtio_rng=not crypto, crypto_v1_qemu=crypto)
    check_log(log, faults=bool(flags), crypto=bool(crypto))
    if crypto:
        print("Virtual Crypto v1: two seeder processes each read 192 bytes without virtio RNG")
    if flags:
        print(rng_fault.PASS.decode())
    print("Seeder: stock and retry rejected absent HWRNG, late and ready providers served clients")


if __name__ == "__main__":
    main()
