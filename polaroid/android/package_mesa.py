#!/usr/bin/env python3
"""Check the four ARM drivers and create a private Soong package outside AOSP."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ram"))
from mesa_files import DRIVERS, dependencies


def module(driver, needed):
    name = Path(driver).stem
    deps = sorted(Path(lib).stem for lib in needed if lib not in
                  {"libc.so", "libm.so", "libdl.so", "libc++.so"})
    stl = "libc++" if "libc++.so" in needed else "none"
    subdir = '    relative_install_path: "egl",\n' if driver.startswith("egl/") else ""
    return f"""cc_prebuilt_library_shared {{
    name: "{name}",
    vendor: true,
    compile_multilib: "32",
    arch: {{
        arm: {{ srcs: ["{driver}"] }},
    }},
{subdir}    stl: "{stl}",
    shared_libs: {json.dumps(deps)},
    strip: {{ none: true }},
}}
"""


def package(aosp, out):
    stage = out / "stage/vendor/lib"
    sysroot = out / "sysroot/usr/lib"
    target = out / "mesa-package"
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    tools = aosp / "prebuilts/clang/host/linux-x86/clang-r584948/bin"
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        dest = Path(tmp)
        (dest / "egl").mkdir()
        blocks = []
        for driver in DRIVERS:
            path = stage / driver
            needed = dependencies(path)
            check = [sys.executable, "-B", aosp / "build/make/tools/check_elf_file.py",
                     "--llvm-readobj", tools / "llvm-readobj", "--soname", path.name]
            for lib in needed:
                folder = stage if lib == "libgallium_dri.so" else sysroot
                check.extend(["--shared-lib", folder / lib])
            subprocess.run([*check, path], check=True)
            print("Checked", driver)
            blocks.append(module(driver, needed))
            shutil.copyfile(path, dest / driver)
        bp = dest / "Android.bp"
        bp.write_text("\n".join(blocks))
        subprocess.run([aosp / "prebuilts/build-tools/linux-x86/bin/bpfmt", "-w", bp], check=True)
        names = " ".join(Path(path).stem for path in DRIVERS)
        (dest / "mesa.mk").write_text(f"PRODUCT_PACKAGES += {names}\n"
                                      "PRODUCT_VENDOR_PROPERTIES += ro.hardware.egl=mid4x10\n")
        dest.rename(target)
    print("Private modules:", target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    package(args.aosp.resolve(), args.out.resolve())
