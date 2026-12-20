"""Virtual GIC test of the single-core Rockchip OP-TEE platform."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import time

from qemu_tee import initrd, verify_client
from rockchip_boot import command, memory_base, verify_handoff
from secure_guest import BOOTARGS


def verify(log, *, split=False, keystore=False, ram_base=0x40000000):
    pos = verify_handoff(log, split=split, ram_base=ram_base)
    if keystore:
        markers = (b"MID4X10-manager-ready=true", b"started service 'keystore2' has pid ",
                    b"Received sys.powerctl='reboot'", b"reboot: Restarting system")
    else:
        verify_client(log)
        markers = (b"device.pta session verified",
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
    card = None
    ram = tmp / "ram.gz"
    args = BOOTARGS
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
    cmd, split = command(work, tmp, kernel, ram, args, card)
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
    verify(console.read_bytes(), split=split, ram_base=memory_base(work), keystore=bool(keystore_policy))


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
