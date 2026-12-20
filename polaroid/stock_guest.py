#!/usr/bin/env python3
"""Check a bounded Android 5.1.1 QEMU mount rehearsal. Never flash or attach devices."""
import argparse
from contextlib import contextmanager, ExitStack
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


def require(ok, message):
    if not ok:
        raise ValueError(message)


@contextmanager
def regular(path, limit, exact=False):
    """Pin each path component before opening. Never open devices for I/O."""
    path = Path(path)
    require(path.is_absolute() and path.anchor == "/" and ".." not in path.parts,
            "use an absolute path without parent traversal")
    flags = os.O_PATH | os.O_NOFOLLOW
    fd = os.open("/", flags | os.O_DIRECTORY)
    try:
        for component in path.parts[1:]:
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode), "expected a regular file")
        require(0 < info.st_size <= limit and (not exact or info.st_size == limit), "wrong input size")
        with open(f"/proc/self/fd/{fd}", "rb") as stream:
            require(os.path.samestat(info, os.fstat(stream.fileno())), "input changed")
            yield stream
    finally:
        os.close(fd)


def ext4_overlay(rc):
    prefix = b"    mount dummy dummy /data remount nosuid nodev noatime rw seclabel,"
    expected = prefix + b"background_gc=on,user_xattr,acl,errors=panic"
    require([line for line in rc.splitlines() if b"/data remount" in line] == [expected],
            "unexpected factory remount")
    return rc.replace(expected, prefix + b"user_xattr,acl,errors=panic", 1)


def verify(log, *, remount=False):
    require(log.count(b"Linux version ") == 1 and b"Linux version 4.9.337 " in log,
            "expected one Linux 4.9.337 boot")
    require(not any(m in log for m in (b"permissive=1", b"Kernel panic", b"Oops:",
                                       b"Timed out waiting for /dev/.coldboot_done",
                                       b"fs_mgr: Failed to mount", b"enforcing=0")),
            "unexpected boot failure or mode")
    checks = [b"SELinux:  Starting in enforcing mode", b"SELinux:  86 classes, 5342 rules",
              b"SELinux: the above unknown classes and permissions will be denied"]
    for disk, mount in zip(b"abcd", (b"system", b"cache", b"metadata", b"data")):
        checks += [b"EXT4-fs (vd%c): mounted filesystem" % disk,
                   b"fs_mgr: __mount(source=/dev/block/vd%c,target=/%s,type=ext4)=0" % (disk, mount)]
    end = 0
    for check in checks:
        pos = log.find(check, end)
        require(pos >= 0, "missing " + check.decode())
        end = pos + len(check)
    require(b'comm="healthd"' in log[end:] and b"permissive=0" in log[end:],
            "missing enforced healthd event")
    if remount:
        require(b"EXT4-fs (vdd): re-mounted. Opts: user_xattr,acl,errors=panic" in log[end:]
                and b"Unrecognized mount option" not in log, "ext4 remount unverified")
        return "Disposable ext4 data remounted. Full boot and recovery unverified."
    return "Stock fs_mgr mounted four volumes under SELinux. Full boot and recovery unverified."


def run(work, boot, kernel, system, *, remount=False):
    disks = [("stock", "/dev/fdset/1", "on")]
    fstab = ["/dev/block/vda /system ext4 ro,noatime,nodiratime,noauto_da_alloc wait"]
    for letter, name, size in (("b", "cache", 64), ("c", "metadata", 32), ("d", "data", 512)):
        image = work / (name + ".ext4")
        with image.open("xb") as out:
            out.truncate(size << 20)
        subprocess.run(["mkfs.ext4", "-q", "-L", name, "-O",
                        "^64bit,^metadata_csum,^orphan_file,^huge_file", image],
                       check=True, stdin=subprocess.DEVNULL)
        disks.append((name, str(image), "off"))
        entry = f"/dev/block/vd{letter} /{name} ext4 noatime,nodiratime,nosuid,nodev,noauto_da_alloc,discard wait"
        fstab.append(entry + (",encryptable=/metadata/key_file" if name == "data" else ""))
    name = "fstab.rk30board.bootmode.emmc"
    (work / name).write_text("\n".join(fstab) + "\n")
    ramdisk = boot.read()
    files = [name]
    if remount:
        init = "init.rockchip.rc"
        rc = subprocess.run(["cpio", "--quiet", "-i", "--to-stdout", init],
                            input=ramdisk, stdout=subprocess.PIPE, check=True, cwd=work).stdout
        (work / init).write_bytes(ext4_overlay(rc))
        (work / init).chmod(0o750)
        files.append(init)
    with (work / "initramfs").open("xb") as out:
        out.write(ramdisk)
        subprocess.run(["cpio", "-o", "-H", "newc", "--owner=0:0", "--quiet"], cwd=work,
                       input=("\n".join(files) + "\n").encode(), stdout=out, check=True)
    (work / "kernel").write_bytes(kernel.read())
    args = ["unshare", "-Urn", "qemu-system-arm", "-M", "virt", "-accel", "tcg", "-cpu", "cortex-a7",
            "-smp", "1", "-m", "1024", "-no-user-config", "-nodefaults", "-display", "none",
            "-nic", "none", "-monitor", "none", "-no-reboot", "-serial", "file:serial",
            "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
            "-kernel", "kernel", "-initrd", "initramfs", "-append",
            "console=ttyAMA0 earlycon=pl011,0x09000000 loglevel=8 androidboot.hardware=rk30board androidboot.mode=emmc",
            "-add-fd", f"fd={system.fileno()},set=1"]
    for bus, (key, file, ro) in enumerate(disks):
        args += ["-drive", f"if=none,file={file},format=raw,id={key},readonly={ro}",
                 "-device", f"virtio-blk-device,drive={key},bus=virtio-mmio-bus.{bus}"]
    try:
        subprocess.run(args, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       timeout=35, check=True, pass_fds=(system.fileno(),))
    except subprocess.TimeoutExpired:
        pass
    with regular(work / "serial", 4 << 20) as trace:
        return verify(trace.read(), remount=remount)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ext4-remount", action="store_true",
                        help="Remove only the F2FS option from the disposable guest remount")
    for key in ("expected", "ramdisk", "kernel", "system"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    with regular(args.expected, 512) as stream:
        hashes = stream.read().splitlines()
        require(len(hashes) == 3 and all(re.fullmatch(rb"[0-9a-f]{64}", s) for s in hashes),
                "provide three locally trusted SHA-256 values")
    with ExitStack() as stack:
        inputs = [stack.enter_context(regular(args.ramdisk, 2373632, True)),
                  stack.enter_context(regular(args.kernel, 8 << 20)),
                  stack.enter_context(regular(args.system, 2 << 30, True))]
        for stream, expected in zip(inputs, hashes):
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                digest.update(chunk)
            require(digest.hexdigest().encode() == expected, "different local input")
            stream.seek(0)
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="stock-guest-") as private:
            print(run(Path(private), *inputs, remount=args.ext4_remount))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc) if isinstance(exc, ValueError) else "Stock probe failed") from None
