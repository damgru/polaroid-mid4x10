#!/usr/bin/env python3
"""Boot an archive under an independent ARM kernel. Diskless by default."""
import argparse
import json
import os
import select
import socket as unix_socket
import time
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from .build import build
else:
    from build import build


def power_press(proc, path, deadline):
    """Wait for the guest to open evdev before pulsing QEMU virt's PL061 line."""
    data = bytearray()

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise subprocess.TimeoutExpired(proc.args, 0)
        return seconds

    while b"MID4X10-power-key-ready\n" not in data.replace(b"\r", b""):
        if not select.select([proc.stdout], [], [], remaining())[0]:
            raise subprocess.TimeoutExpired(proc.args, 0)
        chunk = os.read(proc.stdout.fileno(), 8192)
        if not chunk:
            raise ValueError(f"Guest stopped before power key probe: {data[-512:]!r}")
        data.extend(chunk)
    with unix_socket.socket(unix_socket.AF_UNIX) as client:
        client.settimeout(min(4, remaining()))
        client.connect(str(path))
        with client.makefile("rb") as stream:
            if "QMP" not in json.loads(stream.readline()):
                raise ValueError("Missing QMP greeting")
            for cmd in ("qmp_capabilities", "system_powerdown"):
                client.sendall(json.dumps({"execute": cmd}).encode() + b"\n")
                for _ in range(32):
                    client.settimeout(min(4, remaining()))
                    reply = json.loads(stream.readline())
                    if "event" in reply:
                        continue
                    if "return" not in reply:
                        raise ValueError("QEMU rejected power key probe")
                    break
                else:
                    raise ValueError("Missing QMP reply")
    return bytes(data)


def run_guest(kernel, payload, memory, cmdline="rdinit=/init", *, system_disk=None, cpus=1, sd=False,
              inspect_card=None, network=False, dtb=None, timeout=45, capture=None, inspect_timeout=None,
              virtio_rng=False, touch_once=False, power_key=False, crypto_v1_qemu=None):
    if crypto_v1_qemu and (virtio_rng or dtb or system_disk or network or touch_once or power_key or sd):
        raise ValueError("Crypto v1 requires an isolated diskless guest without virtio RNG")
    env = os.environ.copy()
    env.pop("MID4X10_MINI_SRAM", None)
    env.pop("MID4X10_RNG", None)
    if crypto_v1_qemu:
        env["MID4X10_RNG"] = "1"
    if power_key and (touch_once or system_disk is not None or capture is not None or network or dtb):
        raise ValueError("Power key requires a dedicated diskless virt guest")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "initramfs.gz"
        path.write_bytes(payload)
        drives = []
        copy_card = inspect_card is not None or inspect_timeout is not None
        if copy_card and not sd:
            raise ValueError("Card inspection requires SD")
        if sd and system_disk is None:
            raise ValueError("Missing virtual SD card")
        if system_disk is not None:
            if not system_disk.is_file() or system_disk.is_symlink():
                raise ValueError("Expected a regular virtual system disk")
            backend = system_disk
            if copy_card:
                backend = Path(tmp) / "guest.raw"
                subprocess.run(["cp", "--sparse=always", "--reflink=auto", "--",
                                system_disk, backend], check=True)
            filename = str(backend.resolve()).replace(",", ",,")
            if sd:
                # SDHCI requires a writable backend. Only a disposable copy may retain writes.
                overlay = "" if copy_card else "snapshot=on,"
                drives = ["-drive", f"if=none,id=sys,format=raw,{overlay}file={filename}",
                          "-device", "sdhci-pci", "-device", "sd-card,drive=sys"]
            else:
                drives = ["-drive", f"if=none,id=sys,format=raw,readonly=on,file={filename}",
                          "-device", "virtio-blk-device,drive=sys"]
        # No tap, forwarding or external connectivity. Only the QEMU DHCP server.
        nic = ["-netdev", "user,id=lan,restrict=on,ipv6=off",
               "-device", "virtio-net-device,netdev=lan"] if network else []
        rng = ["-object", "rng-random,id=entropy,filename=/dev/urandom",
               "-device", "virtio-rng-device,rng=entropy"] if virtio_rng else []
        gate = []
        if power_key:
            key_path = Path(tmp).resolve() / "power.qmp"
            if "," in str(key_path) or len(bytes(key_path)) >= 108:
                raise ValueError("Use a short TMPDIR without commas for the power key socket")
            gate = ["-qmp", f"unix:{key_path},server=on,wait=off"]
        if touch_once:
            # The socket lives only inside this private temporary directory.
            socket = Path(tmp).resolve() / "touch.qmp"
            if "," in str(socket) or len(bytes(socket)) >= 108:
                raise ValueError("Use a short TMPDIR without commas for the touch socket")
            gate = ["-qmp", f"unix:{socket},server=on,wait=off",
                    "-global", "virtio-mmio.force-legacy=false",
                    "-device", "virtio-keyboard-device,id=touchgate"]
            print(f"Private QEMU touch socket {socket}", flush=True)
        with subprocess.Popen([
            crypto_v1_qemu or "qemu-system-arm", "-M", "virt,highmem=off" if sd else "virt", "-cpu", "cortex-a7",
            "-smp", str(cpus), "-m", str(memory),
            "-nodefaults", "-nographic", "-serial", "stdio", "-no-reboot",
            *gate, *drives, *nic, *rng, *(["-dtb", dtb] if dtb else []), "-kernel", kernel, "-initrd", path, "-append", "console=ttyAMA0 " + cmdline
        ], env=env,
            stdin=subprocess.DEVNULL, stdout=capture if capture is not None else subprocess.PIPE,
            stderr=subprocess.STDOUT) as proc:
            try:
                if power_key:
                    deadline = time.monotonic() + timeout
                    try:
                        prefix = power_press(proc, key_path, deadline)
                    except Exception:
                        proc.kill()
                        raise
                    timeout = max(0, deadline - time.monotonic())
                log, _ = proc.communicate(timeout=timeout)
                if power_key:
                    log = prefix + log
            except subprocess.TimeoutExpired:
                proc.kill()
                log, _ = proc.communicate()
                # QEMU has stopped. Never run clean-shutdown checks on this copy.
                if inspect_timeout is not None:
                    inspect_timeout(system_disk, backend)
                if capture is not None:
                    raise SystemExit("Guest observation timed out, see private console log")
                raise SystemExit(f"guest failed to restart: {log[-1024:]!r}")
            if capture is not None:
                if proc.returncode:
                    raise SystemExit(f"Unexpected QEMU exit {proc.returncode}, see private console log")
                capture.seek(0)
                log = capture.read()
            if proc.returncode:
                raise SystemExit(f"unexpected QEMU exit {proc.returncode}: {log[-1024:]!r}")
        if inspect_card:
            inspect_card(system_disk, backend)
    log = log.replace(b"\r", b"")
    return log


def smoke(kernel, require_binder, payload=None, memory=1024, thumb=False, extra=(), first_stage=False, network=False,
          vendor_firmware=False, health_loop=False, power_key=False):
    if payload is None:
        payload = build(thumb=thumb, extra=extra, first_stage=first_stage)
    if build(thumb=thumb, extra=extra, first_stage=first_stage) != payload:
        raise SystemExit("initramfs is not reproducible")
    cmdline = "rdinit=/init"
    if health_loop:
        # Preserve early HealthLoop diagnostics during the sysfs discovery burst.
        cmdline += " printk.devkmsg=on"
    if vendor_firmware:
        cmdline += " firmware_class.path=/vendor/firmware"
    log = run_guest(kernel, payload, memory, cmdline, network=network, power_key=power_key)
    match = re.search(rb"MIDB147PCE51: ARM init entered\n[^\n]+\n"
                      rb"MemTotal:\s+[1-9][0-9]+ kB\nMIDB147PCE51: PID1 ready\n", log)
    if not match or b"Kernel panic" in log:
        raise SystemExit(f"ARM boot failed: {log[-1024:]!r}")
    if b"MIDB147PCE51: requesting reboot" not in log or b"reboot: Restarting system" not in log:
        raise SystemExit(f"missing reboot confirmation: {log[-1024:]!r}")
    if first_stage:
        if b"MIDB147PCE51: early mounts ready" not in log:
            raise SystemExit("Missing early mount confirmation")
        policy = re.search(rb"SELinux policy format supported: ([1-9][0-9]*)\n", log)
        controllers = re.search(rb"cgroup2 controllers: ([^\n]+)\n", log)
        if not policy or not controllers or not {b"cpu", b"memory"} <= set(controllers[1].split()):
            raise SystemExit(f"Missing SELinux or cgroup support: {log[-1024:]!r}")
        print(policy[0].decode() + controllers[0].decode(), end="")
    print(match[0].decode(), end="")
    print("Guest initiated restart")
    if require_binder:
        marker = b"MIDB147PCE51: binderfs protocol 8 x3 ready"
        if marker not in log.split(match[0], 1)[1]:
            raise SystemExit(f"Binder probe failed: {log[-1024:]!r}")
        print(marker.decode())
    return log


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("--require-binder", action="store_true")
    parser.add_argument("--thumb", action="store_true", help="exercise Thumb-2 userspace")
    args = parser.parse_args()
    smoke(args.kernel, args.require_binder, thumb=args.thumb)
