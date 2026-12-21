"""Compile UprobeStats for Android and test ARM32 Quick frames without tracing any process."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from .uprobe_smoke import headers
else:
    from uprobe_smoke import headers


PROBES = {"ArtTest": "ART_TEST", "ProcessManagement": "PROCESS", "DisruptiveApp": "DISRUPTIVE"}
LAYOUT = b"""
#include <stdbool.h>
#include <stddef.h>
#include <uprobestats_bpf_structs.h>
#define SIZE(t, n) _Static_assert(sizeof(struct t) == n, #t)
#define FIELD(t, f, n) _Static_assert(offsetof(struct t, f) == n, #t "." #f)
SIZE(UpdateDeviceIdleTempAllowlistRecord, 296);
FIELD(UpdateDeviceIdleTempAllowlistRecord, duration_ms, 16);
FIELD(UpdateDeviceIdleTempAllowlistRecord, calling_uid, 288);
SIZE(StartActivityAsUser, 160);
FIELD(StartActivityAsUser, request_code, 136);
FIELD(StartActivityAsUser, x0, 152);
SIZE(BindServiceLocked, 656);
FIELD(BindServiceLocked, bind_flags, 520);
FIELD(BindServiceLocked, calling_package, 528);
SIZE(ComponentEnabledSetting, 400);
SIZE(ProcessChange, 264);
SIZE(SetUidTempAllowlistStateRecord, 16);
#ifdef MID4X10_ART_ARM32
SIZE(pt_regs, 72);
FIELD(pt_regs, sp, 52);
FIELD(pt_regs, pc, 60);
#endif
"""


def smoke(aosp):
    root = Path(__file__).resolve().parents[1]
    source = aosp / "packages/modules/UprobeStats"
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        for sub in ("bpf/headers", "bpf_progs", "daemon/core/bpf_handler"):
            shutil.copytree(source / sub, tmp / sub)
        for patch in ("mid4x10-uprobe32.patch", "mid4x10-quick32.patch"):
            subprocess.run(["git", "apply", root / "android" / patch], cwd=tmp, check=True)
        include = tmp / "bpf/headers/include"
        arm = "-DMID4X10_ART_ARM32"
        for target, arch in (("armv7a-linux-androideabi36", "arm"), ("aarch64-linux-android36", "arm64"),
                             ("bpf", "arm64")):
            subprocess.run(["clang", "--target=" + target, *headers(aosp, arch), "-I", include,
                            *([arm] if target == "bpf" else []), "-fsyntax-only", "-x", "c", "-"],
                           input=LAYOUT, check=True)
        # Replace only the BPF API for the host fixture, keeping the real probe C bodies.
        (tmp / "bpf_helpers.h").write_text("#pragma once\n")
        for name, define in PROBES.items():
            src = tmp / f"bpf_progs/{name}.c"
            for flags in ([], [arm]):
                subprocess.run(["clang", "--target=bpf", "-mcpu=v1", "-c", "-O2", "-Wall", "-Wextra", "-Werror",
                                *headers(aosp, "arm64"), "-I", aosp / "system/core/libcutils/include",
                                "-I", include, *flags, src, "-o", tmp / f"{name}.o"], check=True)
            exe = tmp / name
            subprocess.run(["cc", "-no-pie", "-Wall", "-Werror", arm, "-D" + define,
                            f'-DPROBE_SOURCE="{name}.c"', "-I", tmp, "-I", tmp / "bpf_progs", "-I", include,
                            root / "ram/quick_frame.c", "-o", exe], check=True)
            subprocess.run([exe], cwd=tmp, check=True)
    print("PASS six shared layouts, both BPF profiles and three synthetic ARM Quick fixtures")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    smoke(parser.parse_args().aosp.resolve())
