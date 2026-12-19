"""Resolve a private, ARM-only library set for the QEMU EGL loader test."""
import os
from pathlib import Path
import re
import subprocess

DRIVERS = ("libgallium_dri.so", "egl/libEGL_mid4x10.so",
           "egl/libGLESv1_CM_mid4x10.so", "egl/libGLESv2_mid4x10.so")


def dependencies(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular shared object: {path}")
    with path.open("rb") as stream:
        hdr = stream.read(20)
    if hdr[:6] != b"\x7fELF\x01\x01" or hdr[16:] != b"\x03\x00\x28\x00":
        raise ValueError(f"Not ARM32 little-endian ET_DYN: {path}")
    info = subprocess.check_output(["readelf", "-dW", path], text=True)
    if re.findall(r"\(SONAME\).*?\[(.*?)\]", info) != [path.name]:
        raise ValueError(f"Incorrect SONAME: {path}")
    if any(flag in info for flag in ("(TEXTREL)", "(RUNPATH)", "(RPATH)")):
        raise ValueError(f"Unexpected dynamic flags: {path}")
    names = re.findall(r"\(NEEDED\).*?\[(.*?)\]", info)
    if any(not re.fullmatch(r"[a-zA-Z0-9@._+-]+\.so", name) for name in names):
        raise ValueError(f"Unexpected library reference in {path}")
    return names


def mesa_files(product, lib, minigbm=None, *, gralloc=False):
    for directory in ("vendor", "vendor/lib", "vendor/lib/egl"):
        yield directory, 0o40755, b""
    pending = []
    seen = {"libc.so", "libdl.so"}
    for driver in DRIVERS:
        path = lib / driver
        pending.extend(dependencies(path))
        seen.add(path.name)
        yield "vendor/lib/" + driver, 0o100755, path.read_bytes()

    if minigbm:
        pending.extend(dependencies(minigbm))
        seen.add(minigbm.name)
        yield "vendor/lib/" + minigbm.name, 0o100755, minigbm.read_bytes()

    if gralloc:
        yield "vendor/lib/hw", 0o40755, b""
        modules = ["hw/gralloc.minigbm.so", "libmid4x10_gralloc_probe.so"]
        if (minigbm.parent / "mapper.minigbm.so").exists():
            modules.append("hw/mapper.minigbm.so")
        for name in modules:
            path = minigbm.parent / Path(name).name
            pending.extend(dependencies(path))
            seen.add(path.name)
            yield "vendor/lib/" + name, 0o100755, path.read_bytes()
        # This RAM test has no Android property service. Use libhardware's fallback.
        yield "vendor/lib/hw/gralloc.default.so", 0o120777, b"gralloc.minigbm.so"

    yield from system_libraries(product, pending, seen)


def system_libraries(product, pending, seen):
    """Complete an ARM probe's DT_NEEDED closure from local Soong outputs."""
    candidates = {}
    root = product.resolve().parents[2] / "soong/.intermediates"
    for current, dirs, names in os.walk(root):
        if current.endswith("/android_arm_armv7-a-neon_cortex-a7_shared"):
            dirs.clear()
            for name in names:
                if name.endswith(".so"):
                    candidates.setdefault(name, []).append(Path(current) / name)
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        path = product / "system/lib" / name
        if name == "libm.so":
            path = path.parent / "bootstrap" / name
        if not path.is_file() or path.is_symlink():
            options = candidates.get(name, [])
            if len(options) != 1:
                raise ValueError(f"Expected a single ARM product library for {name}")
            path = options[0]
        pending.extend(dependencies(path))
        yield "system/lib/" + name, 0o100755, path.read_bytes()
