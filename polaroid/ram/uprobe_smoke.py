"""Rebuild Android 17 generic probes and check them on a diskless ARM32 kernel."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from .build import archive
    from .smoke import run_guest
else:
    from build import archive
    from smoke import run_guest


def headers(aosp, arch):
    base = aosp / "bionic/libc"
    return ["-nostdlibinc", "-isystem", base / "include", "-isystem", base / "kernel/uapi",
            "-isystem", base / "kernel/uapi" / ("asm-" + arch), "-isystem", base / "kernel/android/uapi"]


def compile_probes(aosp, src, obj, arm):
    subprocess.run(["clang", "--target=bpf", "-mcpu=v1", "-c", "-O2", "-Wall", "-Wextra", "-Werror",
                    *headers(aosp, "arm64"), "-I", aosp / "system/core/libcutils/include",
                    "-I", src / "bpf/headers/include", *(["-DMID4X10_RK3126_KERNEL32"] if arm else []),
                    src / "bpf_progs/GenericInstrumentation.c", "-o", obj], check=True)


def check_records(aosp, src):
    checks = b"""
#include <stdbool.h>
#include <uprobestats_bpf_structs.h>
_Static_assert(sizeof(struct CallResult) == 88, "register sample");
_Static_assert(__builtin_offsetof(struct CallResult, regs) == 8, "regs");
_Static_assert(sizeof(struct CallTimestamp) == 16, "timestamp sample");
_Static_assert(__builtin_offsetof(struct CallTimestamp, timestampNs) == 8, "timestamp");
"""
    for target, arch in (("armv7a-linux-androideabi36", "arm"), ("aarch64-linux-android36", "arm64"),
                         ("bpf", "arm64")):
        subprocess.run(["clang", "--target=" + target, *headers(aosp, arch), "-I", src / "bpf/headers/include",
                        "-fsyntax-only", "-x", "c", "-"], input=checks, check=True)


def samples(tmp):
    # Each generic section references one ring buffer with an LDDW placeholder.
    rows = []
    code = ["struct sample { struct bpf_insn *insns; unsigned count, index, control; };"]
    names = ["call_detail", "call_detail", "call_timestamp"] + [f"call_timestamp_{i}" for i in range(1, 6)]
    for i, name in enumerate(names):
        obj = tmp / ("new.o" if i else "old.o")
        section = tmp / f"code{i}"
        subprocess.run(["llvm-objcopy", "--dump-section", f"uprobe/{name}={section}",
                        obj, tmp / "copy.o"], check=True)
        data = section.read_bytes()
        refs = [j for j in range(0, len(data), 8) if data[j:j+16] == b"\x18\x01" + bytes(14)]
        if len(data) % 8 or len(refs) != 1:
            raise ValueError(f"unexpected ring reference in {name}")
        code.append(f"static unsigned char p{i}[] __attribute__((aligned(8))) = {{" +
                    ",".join(map(str, data)) + "};")
        rows.append(f"{{(struct bpf_insn *)p{i}, {len(data)//8}, {refs[0]//8}, {int(i == 0)}}}")
    code.append("static const struct sample samples[] = {" + ",".join(rows) + "};")
    (tmp / "samples.h").write_text("\n".join(code))


def smoke(aosp, kernel):
    root = Path(__file__).resolve().parents[1]
    module = aosp / "packages/modules/UprobeStats"
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        for sub in ("bpf/headers", "bpf_progs"):
            shutil.copytree(module / sub, tmp / sub)
        handler = Path("daemon/core/bpf_handler/generic_instrumentation.rs")
        (tmp / handler.parent).mkdir(parents=True)
        shutil.copyfile(module / handler, tmp / handler)
        compile_probes(aosp, tmp, tmp / "old.o", False)
        subprocess.run(["git", "apply", root / "android/mid4x10-uprobe32.patch"], cwd=tmp, check=True)
        check_records(aosp, tmp)
        compile_probes(aosp, tmp, tmp / "new.o", True)
        samples(tmp)
        subprocess.run(["clang", "--target=armv7a-linux-gnueabi", "-marm", "-mfloat-abi=soft",
                        "-ffreestanding", "-fno-stack-protector", "-fno-pie", "-nostdlib", "-static",
                        "-fuse-ld=lld", "-Oz", "-Wall", "-Werror", *headers(aosp, "arm"),
                        "-I", tmp, root / "ram/uprobe_load.c", "-o", tmp / "init"], check=True)
        log = run_guest(kernel, archive((tmp / "init").read_bytes()), 1024)
        if (b"invalid bpf_context access off=72 size=8" not in log or
                log.count(b"CONTROL rejected") != 1 or log.count(b"ARM32 accepted") != 7 or b"FAIL" in log):
            raise ValueError(f"unexpected generic probe results: {log[-500:]!r}")
        print("PASS original context rejected at offset 72, seven ARM32 programs loaded without attaching")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("kernel", type=Path)
    args = parser.parse_args()
    smoke(args.aosp.resolve(), args.kernel.resolve())
