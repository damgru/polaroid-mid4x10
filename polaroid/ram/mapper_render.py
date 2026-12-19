#!/usr/bin/env python3
"""Check an ARM32 VKMS client's real Mapper5 CPU path in a diskless one-CPU guest.

Pass --driver repeatedly to compare private libminigbm_gralloc builds.
--negative-driver expects the unpatched VKMS dumb mapper without render-node
support. Its valid lock must fail after a successful import. No AIDL, EGL, KMS
scanout or Android SELinux policy is exercised by this isolated check.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from .build import build
    from .mesa_files import dependencies
    from .smoke import run_guest
else:
    from build import build
    from mesa_files import dependencies
    from smoke import run_guest


def compile_probe(aosp, system, output):
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948/bin/clang++"
    headers = [
        "hardware/interfaces/graphics/mapper/stable-c/include",
        "hardware/libhardware/include_all", "frameworks/native/libs/arect/include",
        "system/core/libcutils/include_outside_system", "system/core/libsystem/include",
        "bionic/libc/include", "bionic/libc/kernel/uapi/asm-arm", "bionic/libc/kernel/uapi",
        "bionic/libc/kernel/android/uapi",
    ]
    bootstrap = system / "lib/bootstrap"
    subprocess.run([
        clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7", "-mthumb",
        "-std=c++20", "-nostdlibinc", "-nostdinc++", "-fno-exceptions", "-fno-rtti",
        "-fPIE", "-pie", "-nostdlib", "-fuse-ld=lld", "-Oz", "-Wall", "-Wextra", "-Werror",
        "-Wl,--dynamic-linker=/system/bin/linker",
        *[arg for header in headers for arg in ("-isystem", aosp / header)],
        Path(__file__).with_suffix(".cc"), bootstrap / "libc.so", bootstrap / "libdl.so",
        "-o", output,
    ], check=True)


def payload(system, executable, library, control):
    vendor = system / "vendor/lib"
    roots = (system / "lib/bootstrap", vendor, system / "lib", system / "system_ext/lib")
    files = {"libminigbm_gralloc.so": library}
    for name in ("mapper.minigbm.so", "gralloc.minigbm.so"):
        files[name] = vendor / "hw" / name
    pending = list(files.values())
    while pending:
        for name in dependencies(pending.pop()):
            if name in files:
                continue
            path = next((base / name for base in roots if (base / name).is_file()
                         and not (base / name).is_symlink()), None)
            if path is None:
                raise ValueError(f"Missing product dependency {name}")
            files[name] = path
            pending.append(path)
    entries = [(d, 0o40755, b"") for d in ("system", "system/bin", "system/lib", "linkerconfig")]
    entries.extend([
        ("linkerconfig/ld.config.txt", 0o100644,
         b"dir.probe = /system/bin\n[probe]\nnamespace.default.isolated = true\n"
         b"namespace.default.search.paths = /system/lib\n"),
        ("system/bin/linker", 0o100755, (system / "bin/bootstrap/linker").read_bytes()),
        ("system/bin/probe", 0o100755, executable.read_bytes()),
    ])
    if control:
        entries.append(("control", 0o100444, b""))
    entries.extend(("system/lib/" + name, 0o100755, path.read_bytes())
                   for name, path in sorted(files.items()))
    return build(thumb=True, extra=entries, first_stage=True)


def verify(log, control):
    expected = []
    if control:
        expected.append(b"VKMS control: renderD128 imported 1024x600, valid lock rejected")
        expected.append(b"VKMS control PASS")
    else:
        for size, count in ((b"1024x600", b"614400"), (b"1x1", b"1")):
            expected.extend([
                b"VKMS Mapper5 uid=10064 card0=EACCES renderD128 " + size + b" CPU pixels verified",
                b"VKMS card0 readback confirmed " + size + b" pixels=" + count,
            ])
        expected.append(b"VKMS mapper PASS")
    expected.append(b"MIDB147PCE51: Android child exited cleanly")
    observed = [line for line in log.splitlines()
                if line.startswith((b"VKMS ", b"MIDB147PCE51: Android child"))]
    if observed != expected or b"Kernel panic" in log:
        raise ValueError("Unexpected Mapper5 guest result: " + repr(observed[-4:]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aosp", type=Path, required=True)
    parser.add_argument("--product", type=Path, required=True, help="OUT/target/product/mid4x10")
    parser.add_argument("--kernel", type=Path, required=True, help="ARM zImage with built-in VKMS render node")
    parser.add_argument("--driver", type=Path, action="append", required=True)
    parser.add_argument("--negative-driver", type=Path)
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("timeout must be positive")
    system = args.product.resolve() / "system"
    cases = [(p, False) for p in args.driver]
    if args.negative_driver:
        cases.append((args.negative_driver, True))
    with tempfile.TemporaryDirectory() as work:
        executable = Path(work) / "probe"
        library = Path(work) / "libminigbm_gralloc.so"
        compile_probe(args.aosp.resolve(), system, executable)
        for index, (source, control) in enumerate(cases, 1):
            if source.is_symlink() or not source.is_file():
                raise ValueError("Expected a regular shared object")
            library.write_bytes(source.read_bytes())
            image = payload(system, executable, library, control)
            log = run_guest(args.kernel, image, 512, cpus=1, timeout=args.timeout)
            verify(log, control)
            print(f"Case {index} passed:", "expected MAP_DUMB lock rejection" if control else
                  "Mapper5 renderD128 + card0 readback, 1024x600 and 1x1")


if __name__ == "__main__":
    main()
