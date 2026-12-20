"""Diskless virtual GIC test of the single-core Rockchip OP-TEE platform."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import time

from qemu_tee import initrd, verify_client
from secure_guest import BOOTARGS

SOURCE = Path(__file__).resolve().parents[1] / "kernel/optee-link"


def verify(log):
    if not log.startswith(b"OPTEE UID CAPS SHM PASS\n") or b"OPTEE FAIL" in log:
        raise ValueError("nonsecure OP-TEE discovery failed")
    verify_client(log)
    pos = 0
    for marker in (b"K/1048576K available", b"optee: dynamic shared memory is enabled",
                   b"optee: initialized driver", b"device.pta session verified",
                   b"ARM32 KeyMintTa SOFTWARE information verified",
                   b"ARM32 KeyMintTa shared state survived last session close",
                   b"ARM32 kmr-wire: four shared memory cases verified",
                   b"ARM32 kmr-hal earlyBootEnded retained after reconnect",
                   b"Android child exited cleanly", b"reboot: Restarting system"):
        if log.count(marker) != 1 or log.find(marker, pos) < 0:
            raise ValueError(f"missing, repeated or out of order {marker!r}")
        pos = log.index(marker, pos) + len(marker)


def run(work, aosp, product, kernel, hal, tmp):
    header = work / "src/core/arch/arm/plat-mid4x10/platform_config.h"
    if header.read_bytes() != (SOURCE / "virt.h").read_bytes():
        raise ValueError("requires --virt-monitor, never use a board ELF")
    core = work / "out/core/tee-pager_v2.bin"
    prefix = os.environ.get("CROSS_COMPILE", "arm-linux-gnueabihf-")
    obj = tmp / "monitor.o"
    subprocess.run([prefix + "as", SOURCE / "monitor.S", "-o", obj], check=True)
    for section in ("text", "nonsecure"):
        subprocess.run([prefix + "objcopy", "-j", "." + section, "-O", "binary",
                        obj, tmp / section], check=True)
    ram = tmp / "ram.gz"
    ram.write_bytes(initrd(aosp, product, tmp, info=True, boot_state=True, hal=hal, ipc=True, early=True))
    tree = tmp / "virt.dtb"
    machine = "virt,secure=on,gic-version=2,highmem=off"
    cmd = ["qemu-system-arm", "-cpu", "cortex-a7", "-m", "2048", "-smp", "1",
           "-nodefaults", "-nic", "none", "-display", "none", "-serial", "stdio",
           "-monitor", "none", "-no-reboot"]
    subprocess.run([*cmd, "-M", f"{machine},dumpdtb={tree}"], check=True, timeout=10)
    subprocess.run(["fdtput", "-ts", tree, "/chosen", "bootargs", BOOTARGS + " mem=1024M"], check=True)
    for key, offset in (("start", 0), ("end", ram.stat().st_size)):
        subprocess.run(["fdtput", "-tu", tree, "/chosen", "linux,initrd-" + key,
                        str(0x48000000 + offset)], check=True)
    for key, value in (("compatible", "linaro,optee-tz"), ("method", "smc")):
        subprocess.run(["fdtput", "-p", "-ts", tree, "/firmware/optee", key, value], check=True)
    cmd.extend(["-M", machine, "-bios", tmp / "text"])
    for path, addr, limit in ((core, 0xb0000000, 0x1000000), (tmp / "nonsecure", 0x41000000, 0x100000),
                              (kernel, 0x44000000, 0x2000000), (tree, 0x46000000, 0x100000),
                              (ram, 0x48000000, 0x8000000)):
        if not path.is_file() or not 0 < path.stat().st_size <= limit or "," in str(path):
            raise ValueError("invalid virtual loader input")
        cmd.extend(["-device", f"loader,file={path},addr={addr:#x},force-raw=on"])
    console = tmp / "normal.log"
    with console.open("wb") as stream, subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=stream) as vm:
        try:
            deadline = time.monotonic() + 30
            while vm.poll() is None and time.monotonic() < deadline:
                log = console.read_bytes()
                if any(m in log for m in (b"reboot: Restarting system", b"Kernel panic", b"OPTEE FAIL")):
                    break
                time.sleep(0.1)
        finally:
            if vm.poll() is None:
                vm.kill()
    verify(console.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("work", "aosp", "product", "kernel", "hal"):
        parser.add_argument(name, type=Path)
    with tempfile.TemporaryDirectory() as tmp:
        run(**vars(parser.parse_args()), tmp=Path(tmp))
    print("PASS virt Rockchip monitor, Linux OP-TEE and Android ARM32 KeyMint earlyBootEnded")
