#!/usr/bin/env python3
"""Make a private, unshared ext4 working copy of a trusted Android VM image."""
import argparse
import os
import re
from pathlib import Path
import subprocess
import tempfile

from check_stock import require
from image_boot import raw_system


def shared(image):
    header = subprocess.check_output(["dumpe2fs", "-h", image], stderr=subprocess.PIPE,
                                     env=dict(os.environ, LC_ALL="C"))
    lines = [line for line in header.splitlines() if line.startswith(b"Filesystem features:")]
    require(len(lines) == 1, "cannot determine ext4 features")
    return b"shared_blocks" in lines[0].split()


EGL = "/system/vendor/lib/egl/libEGL_mid4x10.so"


def software_guest(work):
    from audit_image import Ext4

    fs = Ext4(work)
    for apex in ("gatekeeper.nonsecure", "keymint.rust_nonsecure"):
        fs.regular("/system/vendor/apex/com.android.hardware." + apex + ".apex")
    return fs


def add_indicator(work, tmp):
    from check_audio_boot import low_rate_clip

    fs = software_guest(work)
    directory = "/system/media"
    path = directory + "/bootanimation.zip"
    require(not fs.read("stat", directory), "existing media directory")
    clip = low_rate_clip()
    (tmp / "clip.zip").write_bytes(clip)
    label = "u:object_r:system_file:s0"
    commands = (f"mkdir {directory}\nsif {directory} mode 040755\n"
                f"ea_set {directory} security.selinux {label}\n"
                f"write clip.zip {path}\nsif {path} mode 0100644\n"
                f"ea_set {path} security.selinux {label}\n")
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=tmp,
                            input=commands, capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:], "debugfs failed to add VM animation")
    for item, mode in ((directory, rb"directory\s+Mode:\s+0755\b"), (path, rb"regular\s+Mode:\s+0644\b")):
        require(re.search(mode, fs.read("stat", item)) and fs.label(item) == label.encode(),
                "unexpected VM animation metadata")
    require(fs.contents(path) == clip, "VM animation readback failed")


def replace_vm_egl(work, tmp, package):
    """Change EGL only on a disposable software HAL guest."""
    from ram.mesa_files import dependencies

    fs = software_guest(work)
    old = fs.contents(EGL, limit=8 << 20)
    require(b"vkms" in old and b"rockchip" not in old, "expected VM VKMS EGL")
    label = fs.label(EGL)
    expected = b"u:object_r:same_process_hal_file:s0"
    require(label in (expected, expected + b"\0"), "unexpected VM EGL label")
    library = package / "egl/libEGL_mid4x10.so"
    dependencies(library)
    require(library.stat().st_size <= 8 << 20, "oversized EGL library")
    data = library.read_bytes()
    require(b"rockchip" in data and b"vkms" not in data, "expected Rockchip EGL")
    (tmp / "egl.so").write_bytes(data)
    (tmp / "label").write_bytes(label)
    commands = (f"rm {EGL}\nwrite egl.so {EGL}\nsif {EGL} mode 0100644\n"
                f"ea_set -f label {EGL} security.selinux\n")
    result = subprocess.run(["debugfs", "-w", "-f", "-", work.resolve()], cwd=tmp,
                            input=commands, capture_output=True, text=True, check=True)
    require(not result.stderr.splitlines()[1:], "debugfs failed to replace VM EGL")
    require(fs.contents(EGL, limit=8 << 20) == data and fs.label(EGL) == label,
            "VM EGL readback failed")


def prepare(source, output, *, lvds_egl=None, low_rate=False):
    parent = output.parent.resolve(strict=True)
    require(not parent.is_relative_to(Path(__file__).resolve().parents[1]),
            "choose a private output outside this checkout")
    require(not os.path.lexists(output), "output already exists")
    with tempfile.TemporaryDirectory(dir=parent) as directory:
        tmp = Path(directory)
        raw = raw_system(source, tmp)
        work = tmp / "private.raw"
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", raw, work], check=True)
        work.chmod(0o600)
        if shared(work):
            result = subprocess.run(["e2fsck", "-fy", "-E", "unshare_blocks", work],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            require(result.returncode in (0, 1), "failed to unshare ext4 blocks")
        require(not shared(work), "shared ext4 blocks remain")
        require(work.stat().st_size == raw.stat().st_size, "unexpected size change")
        if lvds_egl is not None:
            replace_vm_egl(work, tmp, lvds_egl)
        if low_rate:
            add_indicator(work, tmp)
        subprocess.run(["e2fsck", "-fn", work], check=True, capture_output=True)
        # Same filesystem, atomic publication. Never overwrite another writer.
        os.link(work, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--lvds-egl", type=Path, metavar="MESA_PACKAGE",
                        help="replace only VKMS EGL in a private nonsecure VM with Rockchip EGL")
    parser.add_argument("--low-rate", action="store_true",
                        help="add the silent 192x32 boot indicator to a software HAL VM without /system/media")
    args = parser.parse_args()
    prepare(args.source, args.output, lvds_egl=args.lvds_egl, low_rate=args.low_rate)
    print("Private ext4 VM copy ready. Verify file contents again after edits.")
