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


def enable_zram(root, product, aosp):
    board = Path(__file__).resolve().parents[1] / "android/mid4x10"
    system = root / "system"
    for name in ("etc/fstab.mid4x10.zram", "etc/init/mid4x10-zram.rc"):
        (system / name).write_bytes((board / Path(name).name).read_bytes())
        (system / name).chmod(0o644)
    contexts = root / "vendor/etc/selinux/vendor_file_contexts"
    mapping = (board / "sepolicy/vendor/file_contexts").read_bytes()
    definitions = [line.split() for line in contexts.read_bytes().splitlines()
                   if line.split()[:1] == [b"/dev/block/zram0"]]
    if definitions and definitions != [mapping.split()]:
        raise ValueError("Unexpected zram0 vendor context")
    if not definitions:
        with contexts.open("ab") as output:
            output.write(b"\n" + mapping)
    # No APEX activation on this test disk. Use the product APEX linker with local Bionic libs.
    (system / "bin/linker").write_bytes((product / "apex/com.android.runtime/bin/linker").read_bytes())
    (system / "bin/linker").chmod(0o755)
    for lib in (system / "lib/bootstrap").glob("*.so"):
        destination = system / "lib" / lib.name
        destination.write_bytes(lib.read_bytes())
        destination.chmod(0o644)
    if (product / "system/bin/mkswap").readlink() != Path("toybox"):
        raise ValueError("Expected the product mkswap toybox applet")
    (system / "bin/mkswap").symlink_to("toybox")
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948/bin/clang"
    libc = aosp / "bionic/libc"
    probe = system / "bin/mid4x10-swap-test"
    subprocess.run([clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
                    "-mthumb", "-fPIE", "-pie", "-nostdlib", "-fuse-ld=lld",
                    "-Wl,--dynamic-linker=/system/bin/linker", "-Oz", "-nostdlibinc",
                    "-isystem", libc / "include", "-isystem", libc / "kernel/uapi",
                    "-isystem", libc / "kernel/uapi/asm-arm", "-isystem", libc / "kernel/android/uapi",
                    Path(__file__).with_name("swap_probe.c"), system / "lib/bootstrap/libc.so",
                    "-o", probe], check=True)
    probe.chmod(0o755)
    rc = system / "etc/init/hw/init.rc"
    reboot = "    setprop sys.powerctl reboot"
    data = rc.read_text()
    if data.count(reboot) != 1:
        raise ValueError("Expected one coldboot reboot action")
    rc.write_text(data.replace(reboot, """    trigger early-boot
    trigger mid4x10-test-done

on mid4x10-test-done
    exec -- /system/bin/mid4x10-swap-test
    setprop sys.powerctl reboot"""))


def populate(root, product, policy, aosp, *, zram=False):
    for name in ("dev", "proc"):
        (root / name).mkdir()
    for name, mode, data in second_stage.entries(product, policy, aosp, system_disk=True, toybox=zram):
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
    if zram:
        enable_zram(root, product, aosp)
    # The host may have a restrictive umask. Keep the guest paths searchable.
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink() and path.is_dir():
            path.chmod(0o755)


def make_disk(tmp, product, policy, aosp, *, zram=False):
    root = tmp / "root"
    root.mkdir()
    populate(root, product, policy, aosp, zram=zram)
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
        # Run the test-only memory exerciser in the existing toolbox domain.
        if zram and path == "/system/bin/mid4x10-swap-test":
            label = "u:object_r:toolbox_exec:s0"
        commands.extend([f"set_inode_field {path} uid 0", f"set_inode_field {path} gid 0",
                         f"ea_set {path} security.selinux {label}"])
    result = subprocess.run(["debugfs", "-w", "-f", "-", disk],
                            input="\n".join(commands) + "\n", text=True, capture_output=True, check=True)
    if result.stderr.splitlines()[1:]:
        raise ValueError(result.stderr)
    subprocess.run(["e2fsck", "-fn", disk], check=True, stdout=subprocess.PIPE,
                   stderr=subprocess.STDOUT)
    return disk


def verify_zram(log):
    before = log.find(b"] MID4X10-coldboot-ready=true\n")
    after = log.find(b"Received sys.powerctl='reboot'")
    action = log.find(b"processing action (early-boot) from (/system/etc/init/mid4x10-zram.rc:")
    swaps = re.findall(rb"Adding [^\n]+ swap on [^\n]+", log)
    if (len(swaps) != 1 or not re.match(
            rb"Adding 524284k swap on /dev/block/zram0\.\s+Priority:100 ", swaps[0])
            or not 0 <= before < action < log.find(swaps[0]) < after):
        raise ValueError(f"Expected only a 512 MiB zram0 swap device after coldboot: {swaps!r}")

    test = re.search(rb"Service 'exec [0-9]+ \(/system/bin/mid4x10-swap-test\)' "
                     rb"\(pid [0-9]+\) exited with status 0 ", log)
    if not test or not log.find(swaps[0]) < test.start() < after:
        raise ValueError("Page-out and data verification did not complete successfully")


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
    parser.add_argument("--zram", action="store_true", help="exercise the board swap configuration")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        disk = make_disk(Path(tmp), args.product, args.policy, args.aosp, zram=args.zram)
        payload = first_stage((args.product / "ramdisk/init").read_bytes())
        log = run_guest(args.kernel, payload, 1024, "rdinit=/init androidboot.hardware=virt "
                        "printk.devkmsg=on loglevel=8 panic=1", system_disk=disk, cpus=4)
        verify(log)
        if args.zram:
            verify_zram(log)
            print("Android activated zram0 with 524284 KiB usable swap at priority 100")
            print("8 MiB data verified after page-out and swap-in")
        print("Android mounted the virtio system disk, switched root and completed coldboot")
