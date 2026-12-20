"""Boot a Cortex-A7 virt machine with TF-A and OP-TEE on a private snapshot."""
import subprocess
import time


def boot(tmp, bios, kernel, ram, bootargs, *, card=None, timeout=45, rng=False, stop=None,
         framework=False, dual=False):
    tree = tmp / "virt.dtb"
    secure = tmp / "secure.log"
    machine = "virt,secure=on,highmem=off"
    cmd = ["qemu-system-arm", "-cpu", "cortex-a7", "-m", "1024", "-smp", "2" if dual else "1",
           "-nodefaults", "-nic", "none", "-nographic", "-no-reboot", "-serial", "stdio",
           "-serial", "file:" + str(secure)]
    if card is not None:
        cmd.extend(["-drive", f"if=none,id=sys,format=raw,snapshot=on,file={card}",
                    "-device", "sdhci-pci", "-device", "sd-card,drive=sys"])
    if rng:
        cmd.extend(["-device", "virtio-rng-device"])
    subprocess.run([*cmd, "-M", f"{machine},dumpdtb={tree}"], check=True, timeout=10)
    # fdtput also removes the padding so TF-A can expand this DT in place.
    subprocess.run(["fdtput", "-ts", tree, "/chosen", "bootargs",
                    bootargs], check=True)
    for key, offset in (("start", 0), ("end", ram.stat().st_size)):
        subprocess.run(["fdtput", "-tu", tree, "/chosen", "linux,initrd-" + key,
                        str(0x48000000 + offset)], check=True)
    # The secure firmware can park the CPU on reboot. End observation at
    # the kernel restart marker without relying on QEMU reset behavior.
    console = tmp / "normal.log"
    with console.open("wb") as stream, subprocess.Popen(
            [*cmd, "-M", machine, "-bios", bios, "-dtb", tree,
             "-device", f"loader,file={kernel},addr=0x44000000,force-raw=on",
             "-device", f"loader,file={ram},addr=0x48000000,force-raw=on"],
            stdin=subprocess.PIPE if framework else subprocess.DEVNULL, stdout=stream) as vm:
        try:
            deadline = time.monotonic() + timeout
            requested = False
            while vm.poll() is None:
                current = console.read_bytes()
                if framework and not requested and b"started service 'surfaceflinger' has pid " in current:
                    # Use only the disposable userdebug VM's serial shell.
                    vm.stdin.write(b"logcat -b events -b system -b main -b crash -v brief "
                                   b"boot_progress_preload_start:I boot_progress_preload_end:I "
                                   b"boot_progress_pms_ready:I boot_progress_ams_ready:I ActivityManager:I Watchdog:W LockSettingsService:I "
                                   b"boot_progress_enable_screen:I UserController:I uc_send_user_broadcast:I "
                                   b"am_proc_bound:I am_proc_died:I artd:I ArtService:I PackageManager:I "
                                   b"keystore2:I odsign:I boot_progress_system_run:I Zygote:I SystemServer:I AndroidRuntime:E '*:S'\n")
                    vm.stdin.flush()
                    requested = True
                observed = stop(current) if callable(stop) else stop and stop in current
                if b"reboot: Restarting system" in current or observed:
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError("guest observation deadline reached")
                time.sleep(0.1)
        finally:
            if vm.poll() is None:
                vm.kill()
        log = console.read_bytes()
    return log, secure.read_bytes()
