"""Run the product seeder against a private CPU jitter FIFO in diskless QEMU."""
import argparse
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from . import seeder_smoke as seeder
else:
    import seeder_smoke as seeder


def check_log(log):
    if any(error in log for error in (b"jitter failed", b"Android child failed", b"Kernel panic",
                                      b"Hanging forever", b"panicked at", b"Internal error:")):
        raise ValueError("Unexpected guest failure")
    expected = [b"binderfs protocol 8 x3 ready"]
    for first in (1, 257, 513):
        expected.extend([f"jitter waiting client={first}".encode(),
                         f"jitter partial client={first} consumed=191".encode()])
        if first < 513:
            expected.extend(f"jitter served client={client} bytes=496".encode()
                            for client in (first, first + 255))
    expected.extend([b"prng_seeder: launch terminated: Err(HWRNG read failed in reseed",
                     b"early eof)", b"jitter rejected client=513 exit=255",
                     b"Android child exited cleanly", b"reboot: Restarting system"])
    if log.count(b"jitter ") != 11 or log.count(b"launch terminated") != 1:
        raise ValueError("Unexpected client or service events")
    pos = 0
    for marker in expected:
        at = log.find(marker, pos)
        if at < 0 or log.count(marker) != 1:
            raise ValueError(f"Missing, duplicate or misplaced event: {marker!r}")
        pos = at + len(marker)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "product", "kernel", "library"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    system = args.product.resolve() / "system"
    lib = args.library.resolve()
    git = ["git", "-C", lib]
    if (subprocess.check_output([*git, "rev-parse", "HEAD"]).strip() !=
            b"e783cf1c450bce4d72f95c9f9c84546a6094976a" or
            subprocess.check_output([*git, "status", "--porcelain", "--ignored"])):
        raise ValueError("Expected clean Jitterentropy v3.7.0 sources")
    seeder.check_services((system / "etc/init/prng_seeder.rc").read_text(), seeder.RC.read_text())
    extra = list(seeder.guest_files(system, None))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "bin").mkdir()
        (root / "lib").symlink_to(system / "lib")
        _, wait, _, interval = seeder.RETRY.split()
        toolchain = args.aosp / "prebuilts/clang/host/linux-x86/clang-r584948"
        flags = ["-O0", "-fwrapv", "-fstack-protector-strong", "-Wall", "-Werror",
                 f'-DWAIT_MS="{wait}"', f'-DRETRY_MS="{interval}"', "-I", lib, "-I", lib / "src",
                 *sorted((lib / "src").glob("*.c")),
                 toolchain / "lib/clang/22/lib/linux/libclang_rt.builtins-arm-android.a"]
        seeder.compile_probe(root, args.aosp, "probe", "jitter_seeder.c", flags)
        extra.append(("system/bin/probe", 0o100755, (root / "bin/probe").read_bytes()))
    data = seeder.build(thumb=True, extra=extra, first_stage=True)
    log = seeder.run_guest(args.kernel, data, 1024, timeout=90)
    check_log(log)
    print("Android seeder served 512 clients, then rejected a truncated reseed and exited 255")


if __name__ == "__main__":
    main()
