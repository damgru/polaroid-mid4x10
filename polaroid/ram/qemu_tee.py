#!/usr/bin/env python3
"""Exercise the OP-TEE driver and Android 17 client ABI on diskless ARM virt."""
import argparse
from pathlib import Path
import subprocess
import time
import tempfile

from bionic_smoke import bootstrap_files
from build import build
from mesa_files import dependencies


def hal_libraries(product, client):
    if client.name != "libhal_check.so":
        raise ValueError("expected the ARM32 HAL test library")
    lib = product / "system/lib"
    seen = {"libc.so", "libdl.so"}
    pending = [client]
    while pending:
        path = pending.pop()
        if path.name in seen:
            continue
        seen.add(path.name)
        for name in dependencies(path):
            pending.append(lib / "bootstrap" / name if name in ("libm.so", "libdl_android.so") else lib / name)
        yield "system/lib/" + path.name, 0o100755, path.read_bytes()


def initrd(aosp, product, tmp, wire=False, info=False, params=False, boot_state=False, hal=None, ipc=False, early=False):
    bootstrap_files(product, tmp)
    libc = aosp / "bionic/libc"
    clang = aosp / "prebuilts/clang/host/linux-x86/clang-r584948/bin/clang"
    subprocess.run([clang, "--target=armv7a-linux-androideabi37", "-mcpu=cortex-a7",
                    "-mthumb", "-fPIE", "-pie", "-nostdlib", "-nostdlibinc", "-fuse-ld=lld",
                    "-Wl,--dynamic-linker=/system/bin/linker", "-Oz", "-isystem", libc / "include",
                    "-isystem", libc / "kernel/uapi/asm-arm", "-isystem", libc / "kernel/uapi",
                    "-isystem", libc / "kernel/android/uapi", Path(__file__).with_name("tee_probe.c"),
                    *(["-DWIRE_TEST", Path(__file__).with_name("tee_wire_client.c")] if wire or info else []),
                    *(["-DINFO_TEST"] if info else []),
                    *(["-DPARAMS_TEST"] if params or boot_state else []),
                    *(["-DBOOT_STATE_TEST"] if boot_state else []),
                    *(["-DEARLY_TEST"] if early else []),
                    *(["-DIPC_TEST" if ipc else "-DHAL_TEST", hal] if hal else []),
                    tmp / "libc.so", "-o", tmp / "probe"], check=True)
    extra = [(d, 0o40755, b"") for d in ("system", "system/bin", "system/lib", "linkerconfig")]
    extra.append(("linkerconfig/ld.config.txt", 0o100644,
                  b"dir.probe = /system/bin\n[probe]\nnamespace.default.isolated = true\n"
                  b"namespace.default.search.paths = /system/lib\n"))
    for name in ("bin/probe", "bin/linker", "lib/libc.so", "lib/libdl.so"):
        extra.append(("system/" + name, 0o100755, (tmp / Path(name).name).read_bytes()))
    if hal:
        extra.extend(hal_libraries(product, hal))
    return build(thumb=True, first_stage=True, extra=extra)


def verify(secure, normal):
    if b"Primary CPU switching to normal world boot" not in secure or b"Panic" in secure:
        raise ValueError("OP-TEE did not complete secure initialization")
    if (b"optee: revision" not in normal and b"early mounts ready" in normal and
            b"Android child failed" in normal and b"reboot: Restarting system" in normal and
            b"Kernel panic" not in normal and b"device.pta session verified" not in normal):
        raise ValueError("no OP-TEE driver revision and Android client failed after mounts")
    if b"ARM32 kmr-hal initial boot state failed" in normal:
        raise ValueError("Android HAL initial boot state failed")
    if b"ARM32 kmr-hal remote validation failed" in normal:
        raise ValueError("Android HAL remote validation failed")
    if b"ARM32 kmr-hal Binder test failed" in normal:
        raise ValueError("Android HAL Binder test failed")
    if b"ARM32 kmr-hal reconnect test failed" in normal:
        raise ValueError("Android HAL reconnect test failed")
    if b"ARM32 kmr-wire exchange failed" in normal:
        raise ValueError("OP-TEE wire exchange failed")
    for marker in (b"optee: revision 4.9 ", b"optee: initialized driver", b"early mounts ready",
                   b"Bionic ARM32: OP-TEE client GP TZ REG_MEM and device.pta session verified", b"Android child exited cleanly",
                   b"requesting reboot", b"reboot: Restarting system"):
        if marker not in normal:
            raise ValueError(f"missing {marker!r}")
    if b"Kernel panic" in normal or b"Android child failed" in normal:
        raise ValueError("guest failed")


def run(args, tmp):
    ram = tmp / "ram.gz"
    info = args.info or args.params or args.boot_state
    bootargs = "console=ttyAMA0 rdinit=/init loglevel=8 panic=1 clk_ignore_unused pd_ignore_unused"
    if args.registry:
        import system_disk
        import sd_card
        import tee_registry
        client, policy = args.registry
        disk = system_disk.make_disk(tmp, args.product, policy, args.aosp, zram=True, sd=True,
                                     services=args.product, tee_client=client, keystore=args.keystore,
                                     entropy=args.entropy, agreement_probe=args.agreement and not args.keystore,
                                     module_hash=args.module_hash, vold=args.vold)
        card, uid = sd_card.make_card(tmp, disk, metadata=args.module_hash)
        bootargs += " printk.devkmsg=on androidboot.hardware=mid4x10 androidboot.boot_part_uuid=" + uid
        init = (args.product / "ramdisk/init").read_bytes()
        ram.write_bytes(system_disk.first_stage(init, sd=True, metadata=args.module_hash))
    else:
        ram.write_bytes(initrd(args.aosp, args.product, tmp, args.wire, info, args.params, args.boot_state,
                               args.hal or args.ipc or args.early_boot_ended,
                               bool(args.ipc or args.early_boot_ended), bool(args.early_boot_ended)))
    tree = tmp / "virt.dtb"
    secure = tmp / "secure.log"
    machine = "virt,secure=on,highmem=off"
    cmd = ["qemu-system-arm", "-cpu", "cortex-a7", "-m", "1024", "-smp", "1",
           "-nodefaults", "-nic", "none", "-nographic", "-no-reboot", "-serial", "stdio",
           "-serial", "file:" + str(secure)]
    if args.registry:
        cmd.extend(["-drive", f"if=none,id=sys,format=raw,snapshot=on,file={card}",
                    "-device", "sdhci-pci", "-device", "sd-card,drive=sys"])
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
            [*cmd, "-M", machine, "-bios", args.bios, "-dtb", tree,
             "-device", f"loader,file={args.kernel},addr=0x44000000,force-raw=on",
             "-device", f"loader,file={ram},addr=0x48000000,force-raw=on"],
            stdin=subprocess.DEVNULL, stdout=stream) as vm:
        try:
            deadline = time.monotonic() + 45
            while vm.poll() is None and b"reboot: Restarting system" not in console.read_bytes():
                if time.monotonic() >= deadline:
                    raise TimeoutError("no guest restart marker")
                time.sleep(0.1)
        finally:
            if vm.poll() is None:
                vm.kill()
        log = console.read_bytes()
    if args.registry:
        log = log.replace(b"\r\n", b"\n")
        firmware = secure.read_bytes()
        if (b"Primary CPU switching to normal world boot" not in firmware or b"Panic" in firmware
                or b"optee: initialized driver" not in log):
            raise ValueError("OP-TEE registration guest failed to start")
        system_disk.verify(log, sd=True, online=1)
        system_disk.verify_zram(log)
        system_disk.verify_manager(log)
        tee_registry.verify(log)
        if args.module_hash:
            tee_registry.verify_modules(log, firmware)
            if args.vold:
                tee_registry.verify_vold(log, firmware)
                print("vdc and vold earlyBootEnded confirmed in a fresh OP-TEE session")
            print("keystore2 module hash matched three active APEX packages and rejected replacement")
        if args.agreement:
            tee_registry.verify_agreement(log, firmware, args.keystore)
            print("OP-TEE SharedSecret agreement passed via " + ("keystore2" if args.keystore else "Binder probe"))
        if args.entropy:
            tee_registry.verify_entropy(log)
            print("OP-TEE system PTA accepted 64 bytes via Android KeyMint addRngEntropy")
        if args.keystore:
            if not args.agreement:
                tee_registry.verify_keystore(log)
            print("Android keystore2 V6 remote security level passed (six services, SOFTWARE diagnostic)")
        print("Android servicemanager KeyMint and SharedSecret lookup and OP-TEE earlyBootEnded passed")
        return
    verify(secure.read_bytes(), log)
    if args.early_boot_ended:
        if b"ARM32 kmr-hal earlyBootEnded retained after reconnect" not in log:
            raise ValueError("missing earlyBootEnded result")
        print("Remote earlyBootEnded passed twice with OP-TEE state checked after reconnect")
    if args.ipc:
        if b"ARM32 kmr-hal remote Binder calls passed" not in log:
            raise ValueError("missing Android HAL Binder result")
        print("Remote Binder KeyMint and SharedSecret calls passed")
    if args.hal:
        if b"ARM32 kmr-hal verified across OP-TEE reconnects" not in log:
            raise ValueError("missing Android HAL result")
        print("Android HAL getHardwareInfo and two getSharedSecretParameters calls passed")
    if args.boot_state:
        if b"ARM32 KeyMintTa shared state survived last session close" not in log:
            raise ValueError("missing reconnect verification")
        print("KeyMintTa parameters matched for overlapping clients and after last session close")
    if args.params:
        if b"ARM32 KeyMintTa parameters verified across sessions" not in log:
            raise ValueError("missing parameter check")
        print("KeyMintTa shared secret parameters passed across two sessions")
    if info:
        if b"ARM32 KeyMintTa SOFTWARE information verified" not in log:
            raise ValueError("missing software diagnostic response")
        print("KeyMintTa SOFTWARE hardware info and command restrictions passed")
    if args.wire or info:
        if b"ARM32 kmr-wire: four shared memory cases verified" not in log:
            raise ValueError("missing ARM32 wire results")
        print("ARM32 kmr-wire request, unavailable response and buffer checks passed")
    print("OP-TEE 4.9 and Bionic ARM32 device.pta session passed on QEMU Cortex-A7. No operational KeyMint service.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wire", action="store_true", help="require the optional Rust diagnostic TA")
    parser.add_argument("--info", action="store_true", help="also run Android KeyMintTa hardware info in OP-TEE")
    parser.add_argument("--vold", action="store_true", help="use product vdc and vold with --module-hash")
    parser.add_argument("--module-hash", action="store_true", help="activate a product APEX and test keystore2")
    parser.add_argument("--agreement", action="store_true", help="check SharedSecret via keystore2 or a probe")
    parser.add_argument("--entropy", action="store_true", help="test 64-byte KeyMint RNG input with --registry")
    parser.add_argument("--keystore", action="store_true", help="also start product keystore2 with --registry")
    state = parser.add_mutually_exclusive_group()
    state.add_argument("--early-boot-ended", type=Path, help="check remote KeyMint lifecycle with libhal_check.so")
    state.add_argument("--registry", nargs=2, type=Path, metavar=("CLIENT", "POLICY"),
                       help="run a disposable Android SD guest with servicemanager and OP-TEE")
    state.add_argument("--ipc", type=Path, help="exercise remote AIDL calls with libhal_check.so")
    state.add_argument("--hal", type=Path, help="test libhal_check.so with the boot-scoped firmware")
    state.add_argument("--boot-state", action="store_true", help="require one retained instance across sessions")
    state.add_argument("--params", action="store_true", help="also check OP-TEE random bytes and session state")
    for name in ("aosp", "product", "kernel", "bios"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.vold and not args.module_hash:
        parser.error("--vold requires --module-hash")
    if args.module_hash and not args.keystore:
        parser.error("--module-hash requires --keystore")
    if args.agreement and not args.registry:
        parser.error("--agreement requires --registry")
    if args.entropy and not args.registry:
        parser.error("--entropy requires --registry")
    if args.keystore and not args.registry:
        parser.error("--keystore requires --registry")
    if args.registry and (args.info or args.wire):
        parser.error("--registry cannot run standalone --wire or --info probes")
    with tempfile.TemporaryDirectory() as directory:
        run(args, Path(directory))
