#!/usr/bin/env python3
"""Exercise a matching private backup pair in two separate ARM guests without host mounts."""
import argparse
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
import stat
import struct
import subprocess
import tarfile
import tempfile
import zipfile

from check_capture import check_sources
from check_stock import require
from check_userdata import validate, verify
from ram.build import archive


def manifest(path, writing):
    out = bytearray([writing])
    with tarfile.open(path, "r:") as source:
        validate(source)
        for member in source.getmembers():
            name = b"/" + member.name.encode()
            attrs = {k.removeprefix("SCHILY.xattr."): v.encode("utf-8", "surrogateescape")
                     for k, v in member.pax_headers.items() if k.startswith("SCHILY.xattr.")}
            label = attrs.pop("security.selinux")
            digest = attrs.pop("security.restorecon_last", b"")
            require(not attrs and label.endswith(b"\0") and len(digest) in (0, 20), "unexpected attribute")
            sec, ns = divmod(int(Decimal(member.pax_headers["mtime"]) * 10**9), 10**9)
            if member.isdir():
                kind, data = stat.S_IFDIR, b""
            elif member.issym():
                kind, data = stat.S_IFLNK, member.linkname.encode()
            else:
                kind, data = stat.S_IFREG, source.extractfile(member).read()
            out.extend(struct.pack("<9I", len(name), kind | member.mode, member.uid, member.gid,
                                   sec, ns, len(label), len(digest), len(data)))
            for part in (name, label, digest, data):
                out.extend(part)
    return bytes(out)


def compile_init(aosp, output):
    tools = aosp / "prebuilts"
    sysroot = tools / "build-tools/sysroots/arm-unknown-linux-musleabihf"
    clang = tools / "clang/host/linux-x86/clang-r584948/bin/clang"
    subprocess.run([clang, "--target=arm-unknown-linux-musleabihf", f"--sysroot={sysroot}",
                    "-mcpu=cortex-a7", "-mthumb", "-Oz", "-Wall", "-Wextra", "-Werror",
                    "-fuse-ld=lld", "-static", "-rtlib=compiler-rt", "-s", "-o", output,
                    Path(__file__).parent / "ram/restore_data.c"], check=True)


def exercise(aosp, kernel, folder, check_captures=False):
    first, second = (folder / f"logical/userdata-{suffix}.tar" for suffix in "ab")
    verify(first, second, folder / "MEDIA.SHA256")
    if check_captures:
        check_sources(folder / "logical", first)
        print("Original COPY streams and four metadata inventories match the PAX pair")
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        init, disk, ram = (tmp / name for name in ("init", "blank.ext4", "ram.gz"))
        compile_init(aosp, init)
        with disk.open("xb") as file:
            file.truncate(256 * 1024**2)
        subprocess.run(["mke2fs", "-q", "-t", "ext4", "-b", "4096", "-I", "256", disk], check=True)
        for writing, source in ((True, first), (False, second)):
            ram.write_bytes(archive(init.read_bytes(), [("data", 0o40755, b""),
                                                        ("manifest", 0o100400, manifest(source, writing))]))
            filename = str(disk).replace(",", ",,")
            access = "off" if writing else "on"
            guest = subprocess.run([
                "qemu-system-arm", "-M", "virt", "-cpu", "cortex-a7", "-m", "512", "-nodefaults",
                "-nographic", "-serial", "stdio", "-no-reboot", "-nic", "none", "-kernel", kernel,
                "-initrd", ram, "-append", "console=ttyAMA0 rdinit=/init panic=1",
                "-drive", f"if=none,id=sys,format=raw,readonly={access},file={filename}",
                "-device", "virtio-blk-device,drive=sys"], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
            log = guest.stdout
            failed = re.search(rb"Restore check failed at [0-9]+ entry [0-9-]+ errno [0-9]+", log)
            if failed:
                raise ValueError(failed[0].decode())
            marker = "Userdata ext4 " + ("restored" if writing else "verified") + " 833 entries"
            require(guest.returncode == 0 and marker.encode() in log and b"Kernel panic" not in log
                    and b"reboot: Restarting system" in log, "guest did not complete")
            result = subprocess.run(["e2fsck", "-fn", disk], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            require(result.returncode == 0, "ext4 check failed")
            print(marker + ", e2fsck clean")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-captures", action="store_true",
                        help="compare against the six original collector files before starting QEMU")
    for key in ("aosp", "kernel", "folder"):
        parser.add_argument(key, type=Path)
    try:
        exercise(**vars(parser.parse_args()))
    except (OSError, ValueError, tarfile.TarError, sqlite3.Error, zipfile.BadZipFile,
            subprocess.SubprocessError) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith("Restore check failed at "):
            raise SystemExit(str(exc)) from None
        raise SystemExit(f"Private ext4 rehearsal failed ({type(exc).__name__})") from None
