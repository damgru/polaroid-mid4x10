#!/usr/bin/env python3
"""Exercise Android first-stage mount and switch_root on a temporary virtio disk."""
import argparse
from pathlib import Path
import re
import stat
import subprocess
import tempfile

if __package__:
    from . import second_stage
    from .build import archive
    from .smoke import run_guest
else:
    import second_stage
    from build import archive
    from smoke import run_guest


FSTAB = b"/dev/block/vda /system ext4 ro,noatime wait,first_stage_mount\n"


def first_stage(init):
    dirs = ("sys", "mnt", "debug_ramdisk", "second_stage_resources", "system")
    return archive(init, [(d, 0o40755, b"") for d in dirs] +
                   [("fstab.virt", 0o100644, FSTAB)])


def populate(root, product, policy, aosp):
    for name in ("dev", "proc"):
        (root / name).mkdir()
    for name, mode, data in second_stage.entries(product, policy, aosp, system_disk=True):
        if name == "etc":
            continue
        if name == "etc/cgroups.json":
            name = "system/etc/cgroups.json"
        if name.endswith("_contexts"):
            partition = name.rsplit("_", 2)[0]
            if partition == "plat":
                partition = "system"
            name = f"{partition}/etc/selinux/{name}"
            (root / name).parent.mkdir(parents=True, exist_ok=True)
        path = root / name
        if stat.S_ISDIR(mode):
            path.mkdir()
        elif stat.S_ISLNK(mode):
            path.symlink_to(data.decode())
            continue
        else:
            path.write_bytes(data)
        path.chmod(stat.S_IMODE(mode))
    profiles = aosp / "system/core/libprocessgroup/profiles/task_profiles.json"
    (root / "system/etc/task_profiles.json").write_bytes(profiles.read_bytes())
    (root / "etc").symlink_to("system/etc")
    (root / "system/etc/fstab.virt").write_bytes(FSTAB)
    # The host may have a restrictive umask. Keep the guest paths searchable.
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink() and path.is_dir():
            path.chmod(0o755)


def make_disk(tmp, product, policy, aosp):
    root = tmp / "root"
    root.mkdir()
    populate(root, product, policy, aosp)
    disk = tmp / "system.raw"
    subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-L", "system", "-d", root,
                    "-E", "root_owner=0:0", disk, "64M"], check=True)
    names = ["/"] + sorted("/" + str(p.relative_to(root)) for p in root.rglob("*"))
    labels = subprocess.run(["matchpathcon", "-N", "-n", "-f", policy / "plat_file_contexts",
                             *names], text=True, capture_output=True, check=True).stdout.splitlines()
    commands = []
    for path, label in zip(names, labels, strict=True):
        if not re.fullmatch(r"/[a-zA-Z0-9._+/\-]*", path) or not re.fullmatch(
                r"u:object_r:[a-zA-Z0-9_]+:s0", label):
            raise ValueError(f"Invalid image entry {path} {label}")
        commands.extend([f"set_inode_field {path} uid 0", f"set_inode_field {path} gid 0",
                         f"ea_set {path} security.selinux {label}"])
    result = subprocess.run(["debugfs", "-w", "-f", "-", disk],
                            input="\n".join(commands) + "\n", text=True, capture_output=True, check=True)
    if result.stderr.splitlines()[1:]:
        raise ValueError(result.stderr)
    subprocess.run(["e2fsck", "-fn", disk], check=True, stdout=subprocess.PIPE,
                   stderr=subprocess.STDOUT)
    return disk


def verify(log):
    mount = b"__mount(source=/dev/block/vda,target=/system,type=ext4)=0: Success"
    if mount not in log or log.find(mount) >= log.find(b"Switching root to '/system'"):
        raise ValueError(f"No successful system mount before switch_root: {log[-1500:]!r}")
    if b"smp: Brought up 1 node, 4 CPUs" not in log:
        raise ValueError("Expected all four guest CPUs online")
    if re.search(rb"[Cc]ontroller [a-z]+ is not found|Failed to read task profiles", log):
        raise ValueError("Incomplete Android process group configuration")
    second_stage.verify(log, system_disk=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("product", type=Path)
    parser.add_argument("aosp", type=Path)
    parser.add_argument("policy", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        disk = make_disk(Path(tmp), args.product, args.policy, args.aosp)
        payload = first_stage((args.product / "ramdisk/init").read_bytes())
        log = run_guest(args.kernel, payload, 1024, "rdinit=/init androidboot.hardware=virt "
                        "printk.devkmsg=on loglevel=8 panic=1", system_disk=disk, cpus=4)
        verify(log)
        print("Android mounted the virtio system disk, switched root and completed coldboot")
