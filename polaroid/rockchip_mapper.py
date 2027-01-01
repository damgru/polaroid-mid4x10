"""Diskless ARM VM test of PRIME export from Rockchip DRM to a VKMS render client."""
import argparse
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from check_stock import require
import monitor_slot
from pack_probe import wait_tree
from qemu_early import virt_psci_tree, virt_sched_clock
from ram import mapper_render
from sd_panel import check_drm


def prepare_tree(args, tree, size):
    tree.write_bytes(wait_tree(args.panel_tree.read_bytes(), panel_build=args.build))
    virt_sched_clock(tree)
    virt_psci_tree(tree, single=True)
    cmd = monitor_slot.prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=4 clk_ignore_unused pd_ignore_unused")
    if getattr(args, "render_node", False):
        compatible = subprocess.check_output(["fdtget", "-ts", tree, "/", "compatible"], text=True).split()
        require("polaroid,midb147pce51" in compatible, "expected the test panel tree")
        subprocess.run(["fdtput", "-ts", tree, "/", "compatible", *compatible, "linux,dummy-virt"], check=True)
    # QEMU virt handles the final reset via HVC. No secure monitor or SD.
    subprocess.run(["fdtput", "-r", tree, "/firmware/optee"], check=True)
    for node, key, value in (("/psci", "compatible", "arm,psci-0.2"), ("/psci", "method", "hvc"),
                             ("/chosen", "bootargs", cmd), ("/chosen", "linux,initrd-start", 0x70000000),
                             ("/chosen", "linux,initrd-end", 0x70000000 + size)):
        subprocess.run(["fdtput", "-p", "-ts" if isinstance(value, str) else "-tu",
                        tree, node, key, str(value)], check=True)


def boot(args, tmp, ram):
    require(0 < len(ram) < 128 << 20, "unexpected mapper initrd size")
    prepare_tree(args, tmp / "tree", len(ram))
    (tmp / "ram").write_bytes(ram)
    # ARM Linux entry: r0=0, r1=3066, r2=DTB, pc=zImage.
    (tmp / "jump").write_bytes(struct.pack("<7I", 0xe3a00000, 0xe59f1004, 0xe59f2004, 0xe59ff004,
                                           3066, 0x65600000, 0x62000000))
    shutil.copyfile(args.build / "arch/arm/boot/zImage", tmp / "zImage")
    cmd = [args.qemu.resolve(strict=True), "-M", "virt", "-cpu", "cortex-a7,cntfrq=24000000",
           "-m", "1536", "-nodefaults", "-nic", "none", "-display", "none", "-serial", "stdio", "-no-reboot"]
    for name, addr in (("jump", 0x60000000), ("tree", 0x65600000), ("ram", 0x70000000), ("zImage", 0x62000000)):
        cpu = ",cpu-num=0" if name == "jump" else ""
        cmd.extend(["-device", f"loader,file={name},force-raw=on,addr={addr:#x}{cpu}"])
    env = {k: v for k, v in os.environ.items() if not k.startswith("MID4X10_")}
    env.update(MID4X10_GIC_ALIAS="1", MID4X10_LVDS="1")
    return subprocess.run(cmd, cwd=tmp, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=60, check=True).stdout


def verify(log, mode, *, camera=False, render_node=False):
    check_drm(log)
    if render_node:
        require(b"QEMU Rockchip render node enabled" in log and b"Initialized vkms" not in log and
                b"reboot: Restarting system" in log and b"WARNING:" not in log,
                "expected the isolated Rockchip render guest")
        mapper_render.verify(log, False, mode, require_reserved=True, camera=camera)
        return
    peer = b"VKMS separate devices card0 renderD128 verified"
    markers = (b"Initialized rockchip 1.0.0 for display-subsystem on minor 0",
               b"Initialized vkms 1.0.0 for vkms on minor 1", peer, b"VKMS mapper PASS",
               b"MIDB147PCE51: Android child exited cleanly", b"reboot: Restarting system")
    offset = 0
    for marker in markers:
        require(log.count(marker) == 1 and marker in log[offset:], "missing or unordered " + marker.decode())
        offset = log.index(marker) + len(marker)
    require(not any(x in log for x in (b"Reboot failed", b"WARNING:", b"QEMU Rockchip render node enabled")),
            "unexpected kernel warning, reset failure or synthetic Rockchip render node")
    mapper_render.verify(log, False, mode, require_reserved=True, rockchip=True, camera=camera)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("aosp", "product", "build", "panel-tree", "qemu", "driver", "mapper"):
        parser.add_argument("--" + name, type=Path, required=True)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--vkms", type=Path)
    target.add_argument("--render-node", action="store_true", help="use the virtual Rockchip render node")
    parser.add_argument("--camera", action="store_true", help="also verify NV12 imports at 640x480 and 638x480")
    args = parser.parse_args()
    marker = (b"QEMU Rockchip render client: guarded PRIME imports with camera NV12" if args.render_node
              else b"Rockchip to VKMS test: guarded PRIME imports")
    require(marker in args.driver.read_bytes(), "unexpected VM allocator variant")
    system = args.product.resolve() / "system"
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work)
        library = tmp / "libminigbm_gralloc.so"
        shutil.copyfile(args.driver, library)
        mapper_render.compile_probe(args.aosp.resolve(), system, tmp / "probe")
        mapper_render.compile_metadata(args.aosp.resolve(), system, library)
        for mode in (None, "heap", "memfd"):
            ram = mapper_render.payload(system, tmp / "probe", library, False, mode, args.mapper,
                                        vkms=args.vkms, camera=args.camera)
            verify(boot(args, tmp, ram), mode, camera=args.camera, render_node=args.render_node)
            frames = " NV12 640x480 and 638x480," if args.camera else ""
            target_name = "Rockchip renderD128" if args.render_node else "Rockchip to VKMS"
            print(f"PASS {target_name}, 1024x600 and 1x1," + frames, mode or "legacy", flush=True)


if __name__ == "__main__":
    main()
