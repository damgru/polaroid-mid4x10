#!/usr/bin/env python3
"""Boot both product init stages with recovery policy and a diskless test rc."""
import argparse
import os
from pathlib import Path
import re
import subprocess

if __package__:
    from .build import archive
    from .smoke import run_guest
else:
    from build import archive
    from smoke import run_guest


RC = b"""on early-init
    write /dev/kmsg MID4X10-early-init
    setrlimit nice 40 40
    start ueventd

service ueventd /system/bin/ueventd
    class core
    seclabel u:r:ueventd:s0
    user root
    shutdown critical

on init && property:ro.cold_boot_done=true
    write /dev/kmsg MID4X10-coldboot-ready=${ro.cold_boot_done}
    setprop sys.powerctl reboot
"""


def binaries(product):
    pending = ["system/bin/init", "system/bin/bootstrap/linker"]
    seen = set()
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        source = product / path
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"Expected regular product binary at {source}")
        yield path, 0o100755, source.read_bytes()
        dynamic = subprocess.check_output(["readelf", "-d", source], text=True,
                                          env={**os.environ, "LC_ALL": "C"})
        for soname in re.findall(r"NEEDED.*?\[(.*?)\]", dynamic):
            if soname == "ld-android.so":  # supplied by the linker
                continue
            if not re.fullmatch(r"[a-zA-Z0-9._+-]+\.so", soname):
                raise ValueError(f"Unexpected dependency {soname!r}")
            bootstrap = "system/lib/bootstrap/" + soname
            pending.append(bootstrap if (product / bootstrap).is_file()
                           else "system/lib/" + soname)


def ramdisk(product, recovery, aosp):
    cgroups = aosp / "system/core/libprocessgroup/profiles/cgroups.recovery.json"
    ueventd = aosp / "system/core/rootdir/ueventd.rc"
    dirs = ("sys mnt debug_ramdisk second_stage_resources system system/bin "
            "system/bin/bootstrap system/lib system/lib/bootstrap linkerconfig apex "
            "bootstrap-apex system/etc system/etc/init system/etc/init/hw data etc "
            "metadata vendor product system_ext odm").split()
    extra = [(d, 0o40755, b"") for d in dirs]
    extra.extend(binaries(product))
    extra.extend([("system/bin/recovery", 0o100400, b""),
                  ("system/etc/init/hw/init.rc", 0o100644, RC),
                  ("system/bin/ueventd", 0o120777, b"init"),
                  ("system/etc/ueventd.rc", 0o100644, ueventd.read_bytes()),
                  ("etc/cgroups.json", 0o100644, cgroups.read_bytes()),
                  ("sepolicy", 0o100644, (recovery / "sepolicy").read_bytes())])
    for partition in ("plat", "vendor", "system_ext", "product", "odm"):
        for kind in ("file", "property"):
            name = f"{partition}_{kind}_contexts"
            extra.append((name, 0o100644, (recovery / name).read_bytes()))
    return archive((product / "ramdisk/init").read_bytes(), extra)


def verify(log):
    for error in (b"Kernel panic", b"InitFatalReboot", b"Failed to setup cgroups",
                  b"avc:  denied", b"avc: denied", b"permissive=1"):
        if error in log:
            raise ValueError(f"Guest error {error!r}: {log[-1500:]!r}")
    offset = 0
    for marker in (b"init first stage started!", b"First stage mount skipped (recovery mode)",
                   b"Loading SELinux policy", b"policy capability functionfs_seclabel=1",
                   b"init second stage started!", b"Using system/app isolation under: /sys/fs/cgroup",
                   b"] MID4X10-early-init\n", b"ueventd: ueventd started!",
                   b"] MID4X10-coldboot-ready=true\n", b"Received sys.powerctl='reboot' from pid: 1 ",
                   b"Reboot ending, jumping to kernel", b"reboot: Restarting system"):
        index = log.find(marker, offset)
        if index < 0:
            raise ValueError(f"Missing {marker!r}: {log[-1800:]!r}")
        offset = index + len(marker)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("product", type=Path)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("--recovery", type=Path, help="override PRODUCT_OUT/recovery/root")
    args = parser.parse_args()
    payload = ramdisk(args.product, args.recovery or args.product / "recovery/root",
                      args.aosp)
    log = run_guest(args.kernel, payload, 1024, "rdinit=/init loglevel=8 printk.devkmsg=on panic=1")
    verify(log)
    print("Both init stages, recovery SELinux policy, ueventd coldboot and reboot passed")
