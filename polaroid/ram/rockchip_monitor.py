"""Virtual GIC test of the single-core Rockchip OP-TEE platform."""
import argparse
import os
import re
from pathlib import Path
import subprocess
import tempfile
import time

from qemu_tee import initrd, verify_client
from secure_guest import BOOTARGS

SOURCE = Path(__file__).resolve().parents[1] / "kernel/optee-link"


def verify(log, *, split=False, keystore=False):
    if not log.startswith(b"OPTEE UID CAPS SHM PASS\n") or b"OPTEE FAIL" in log:
        raise ValueError("nonsecure OP-TEE discovery failed")
    if split:
        banks = re.findall(rb"node +0: \[mem (0x[0-9a-f]+)-(0x[0-9a-f]+)\]", log)
        if [(int(lo, 16), int(hi, 16)) for lo, hi in banks] != [
                (0x40000000, 0x483fffff), (0x49400000, 0x7fffffff)]:
            raise ValueError("unexpected Linux memory banks")
    total = b"K/1032192K available" if split else b"K/1048576K available"
    pos = 0
    markers = (total, b"optee: dynamic shared memory is enabled", b"optee: initialized driver")
    if keystore:
        markers += (b"MID4X10-manager-ready=true", b"started service 'keystore2' has pid ",
                    b"Received sys.powerctl='reboot'", b"reboot: Restarting system")
    else:
        verify_client(log)
        markers += (b"device.pta session verified",
                    b"ARM32 KeyMintTa SOFTWARE information verified",
                    b"ARM32 KeyMintTa shared state survived last session close",
                    b"ARM32 kmr-wire: four shared memory cases verified",
                    b"ARM32 kmr-hal earlyBootEnded retained after reconnect",
                    b"Android child exited cleanly", b"reboot: Restarting system")
    for marker in markers:
        if log.count(marker) != 1 or log.find(marker, pos) < 0:
            raise ValueError(f"missing, repeated or out of order {marker!r}")
        pos = log.index(marker, pos) + len(marker)
    if keystore:
        import system_disk
        import tee_registry
        log = log.replace(b"\r\n", b"\n")
        system_disk.verify(log, sd=True, online=1)
        system_disk.verify_zram(log)
        system_disk.verify_manager(log)
        tee_registry.verify(log)
        tee_registry.verify_keystore(log)


def run(work, aosp, product, kernel, hal, tmp, keystore_policy=None):
    header = work / "src/core/arch/arm/plat-mid4x10/platform_config.h"
    # Also accept the original contiguous virt build.
    defines = dict(re.findall(r"^#define (GIC\w+) (0x[0-9a-f]+)$", header.read_text(), re.M))
    if defines.get("GICD_BASE") != "0x08000000" or defines.get("GICC_BASE") != "0x08010000":
        raise ValueError("requires a virtual GIC, never use a board ELF")
    config = dict(line.split("=", 1) for line in (work / "out/conf.mk").read_text().splitlines()
                  if "=" in line)
    base, size, shm, shared = (int(config["CFG_" + key], 0) for key in
                                ("TZDRAM_START", "TZDRAM_SIZE", "SHMEM_START", "SHMEM_SIZE"))
    split = base == 0x48400000
    if (base, size, shm, shared) not in ((0x48400000, 0xe00000, 0x49200000, 0x200000),
                                          (0xb0000000, 0x1000000, 0xb1000000, 0x200000)):
        raise ValueError("unexpected monitor memory layout")
    core = work / "out/core/tee-pager_v2.bin"
    prefix = os.environ.get("CROSS_COMPILE", "arm-linux-gnueabihf-")
    obj = tmp / "monitor.o"
    subprocess.run([prefix + "as", "--defsym", f"TEE_BASE={base}", "--defsym", f"SHM_BASE={shm}",
                    SOURCE / "monitor.S", "-o", obj], check=True)
    for section in ("text", "nonsecure"):
        subprocess.run([prefix + "objcopy", "-j", "." + section, "-O", "binary",
                        obj, tmp / section], check=True)
    ram = tmp / "ram.gz"
    args = BOOTARGS if split else BOOTARGS + " mem=1024M"
    if keystore_policy:
        import sd_card
        import system_disk
        disk = system_disk.make_disk(tmp, product, keystore_policy, aosp, zram=True, sd=True,
                                     services=product, tee_client=hal, keystore=True)
        card, uid = sd_card.make_card(tmp, disk)
        args += " printk.devkmsg=on androidboot.hardware=mid4x10 androidboot.boot_part_uuid=" + uid
        ram.write_bytes(system_disk.first_stage((product / "ramdisk/init").read_bytes(), sd=True))
    else:
        ram.write_bytes(initrd(aosp, product, tmp, info=True, boot_state=True, hal=hal, ipc=True, early=True))
    tree = tmp / "virt.dtb"
    machine = "virt,secure=on,gic-version=2,highmem=off"
    cmd = ["qemu-system-arm", "-cpu", "cortex-a7", "-m", "1024" if split else "2048", "-smp", "1",
           "-nodefaults", "-nic", "none", "-display", "none", "-serial", "stdio",
           "-monitor", "none", "-no-reboot"]
    if keystore_policy:
        cmd.extend(["-drive", f"if=none,id=sys,format=raw,snapshot=on,file={card}",
                    "-device", "sdhci-pci", "-device", "sd-card,drive=sys"])
    subprocess.run([*cmd, "-M", f"{machine},dumpdtb={tree}"], check=True, timeout=10)
    if split:
        subprocess.run(["fdtput", "-tx", tree, "/memory@40000000", "reg",
                        "0", "40000000", "0", "08400000", "0", "49400000", "0", "36c00000"], check=True)
    subprocess.run(["fdtput", "-ts", tree, "/chosen", "bootargs", args], check=True)
    initrd_base = 0x4a000000 if split else 0x48000000
    for key, offset in (("start", 0), ("end", ram.stat().st_size)):
        subprocess.run(["fdtput", "-tu", tree, "/chosen", "linux,initrd-" + key,
                        str(initrd_base + offset)], check=True)
    for key, value in (("compatible", "linaro,optee-tz"), ("method", "smc")):
        subprocess.run(["fdtput", "-p", "-ts", tree, "/firmware/optee", key, value], check=True)
    cmd.extend(["-M", machine, "-bios", tmp / "text"])
    for path, addr, limit in ((core, base, size), (tmp / "nonsecure", 0x41000000, 0x100000),
                              (kernel, 0x44000000, 0x2000000), (tree, 0x46000000, 0x100000),
                              (ram, initrd_base, 0x8000000)):
        if not path.is_file() or not 0 < path.stat().st_size <= limit or "," in str(path):
            raise ValueError("invalid virtual loader input")
        cmd.extend(["-device", f"loader,file={path},addr={addr:#x},force-raw=on"])
    console = tmp / "normal.log"
    with console.open("wb") as stream, subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=stream) as vm:
        try:
            deadline = time.monotonic() + (90 if keystore_policy else 30)
            while vm.poll() is None and time.monotonic() < deadline:
                log = console.read_bytes()
                if any(m in log for m in (b"reboot: Restarting system", b"Kernel panic", b"OPTEE FAIL")):
                    break
                time.sleep(0.1)
        finally:
            if vm.poll() is None:
                vm.kill()
    verify(console.read_bytes(), split=split, keystore=bool(keystore_policy))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("work", "aosp", "product", "kernel", "hal"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--keystore-policy", type=Path, help="use a disposable SD and Android keystore2")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        run(**vars(options), tmp=Path(tmp))
    if options.keystore_policy:
        print("PASS virt Rockchip monitor, SELinux, Android 17 keystore2 and remote security level")
    else:
        print("PASS virt Rockchip monitor, Linux OP-TEE and Android ARM32 KeyMint earlyBootEnded")
