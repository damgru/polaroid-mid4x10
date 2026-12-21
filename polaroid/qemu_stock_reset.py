#!/usr/bin/env python3
"""Stop a private virtual OP-TEE guest at the first stock board setup call."""
import argparse
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import tempfile

from check_sd_selector import BASE, load
from check_stock import require
from qemu_handoff import compare, connect_debugger, request
from ram.rockchip_boot import SOURCE, check_virtual_gic, layout


# QEMU logs CPU state immediately before each instruction. The last BL
# reaches board setup, where the private debugger stops without resuming.
RESET_PATH = (0, 4, 0x220, *range(0x4e0, 0x4fc, 4), 0x550,
              *range(0x4fc, 0x530, 4), *range(0x554, 0x58c, 4),
              0x530, 0x58c, *range(0x760, 0x77c, 4))


def verify_reset(trace, secure):
    require(secure.count("Primary CPU switching to normal world boot") == 1 and "Panic" not in secure,
            "missing clean OP-TEE return")
    steps = re.findall(r"R15=([0-9a-f]{8})\nPSR=([0-9a-f]{8}) \S+ (.*)$", trace, re.M)
    require(trace.count("PSR=") == len(steps) and
            tuple(int(pc, 16) - BASE for pc, _, _ in steps) == RESET_PATH, "unexpected reset path")
    require(all(mode == "A NS svc32" and int(psr, 16) & 255 == 0x93 for _, psr, mode in steps),
            "unexpected ARM security state or interrupt mask")


def reset_snapshot(sock):
    for offset in (0, 0x528, 0x554, 0x760, 0xf08):
        pc = BASE + offset
        point = f"1,{pc:x},4"
        require(request(sock, "Z" + point) == b"OK", "cannot arm reset breakpoint")
        require(request(sock, "c").startswith((b"T05", b"S05")), "reset did not stop")
        regs = struct.unpack_from("<16I", bytes.fromhex(request(sock, "g").decode()))
        require(regs[15] == pc, "wrong reset PC")
        if offset == 0x528:
            require(regs[0] == BASE + 0x220, "wrong vector base")
        require(request(sock, "z" + point) == b"OK", "cannot clear reset breakpoint")
    require(regs[8] == 0x67ffff28 and regs[13:15] == (0x67ffff20, BASE + 0x77c),
            "unexpected board setup stack or link")
    require(request(sock, "m67ffff24,4") == struct.pack("<I", BASE + 0x534).hex().encode(),
            "wrong saved return address")
    snapshot = struct.unpack("<17I", bytes.fromhex(request(sock, "g").decode()))
    require(snapshot[:16] == regs, "reset registers changed while stopped")
    stack = bytes.fromhex(request(sock, "m67ffff20,e0").decode())
    return snapshot, stack


def boot_monitor(work, payload, observe, verify, *, qemu="qemu-system-arm", vectors=False):
    env = os.environ.copy()
    for key in ("MID4X10_MINI_SRAM", "MID4X10_GIC_ALIAS", "MID4X10_CARD", "MID4X10_LVDS", "MID4X10_STOCK_TIMING", "MID4X10_EMPTY_SLOT", "MID4X10_RNG"):
        env.pop(key, None)
    if vectors:
        env["MID4X10_MINI_SRAM"] = "1"
    # Exclude the two long copy loops from the MiniLoader trace.
    trace_range = "0x60000000+0x28c" if vectors else "0x60000000+0x1000"
    check_virtual_gic(work)
    ram, split, base, size, shm, console = layout(work)
    require(ram == BASE and split and console and "CFG_TEE_CORE_NB_CORE=1" in
            (work / "out/conf.mk").read_text().splitlines(), "expected single-core virtual RK RAM monitor")
    core = work / "out/core/tee-pager_v2.bin"
    require(core.is_file() and 0 < core.stat().st_size <= size and "," not in str(core),
            "invalid virtual OP-TEE image")
    prefix = os.environ.get("CROSS_COMPILE", "arm-linux-gnueabihf-")
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        tmp = Path(directory)
        (tmp / "stock").write_bytes(payload)
        # Only the secure reset section is used. No nonsecure trampoline.
        subprocess.run([prefix + "as", "--defsym", f"TEE_BASE={base}", "--defsym", f"NS_ENTRY={BASE}",
                        "--defsym", f"SHM_BASE={shm}", SOURCE / "monitor.S", "-o", "monitor.o"],
                       cwd=tmp, check=True)
        subprocess.run([prefix + "objcopy", "-j", ".text", "-O", "binary", "monitor.o", "bios"],
                       cwd=tmp, check=True)
        cmd = [qemu, "-M", "virt,secure=on,gic-version=2,highmem=off", "-cpu", "cortex-a7",
               "-m", "1536", "-smp", "1", "-nodefaults", "-nic", "none", "-display", "none",
               "-monitor", "none", "-serial", "null", "-serial", "file:secure", "-no-reboot", "-bios", "bios",
               "-device", f"loader,file={core.resolve()},addr={base:#x},force-raw=on",
               "-device", f"loader,file=stock,addr={BASE:#x},force-raw=on",
               "-accel", "tcg,one-insn-per-tb=on", "-d", "cpu", "-dfilter", trace_range, "-D", "trace",
               "-S", "-gdb", "unix:stop,server=on,wait=off"]
        with socket.socket(socket.AF_UNIX) as sock, subprocess.Popen(cmd, cwd=tmp, env=env, stdin=subprocess.DEVNULL) as vm:
            try:
                connect_debugger(sock, vm, str(tmp / "stop"))
                result = observe(sock)
            finally:
                if vm.poll() is None:
                    vm.kill()
        verify((tmp / "trace").read_text(), (tmp / "secure").read_text())
        return result


def mini_snapshot(sock, image):
    target = 0x6300d014
    for pc in (BASE, BASE + 0x23c, BASE + 0x254, BASE + 0x278, target):
        point = f"1,{pc:x},{2 if pc == target else 4}"
        require(request(sock, "Z" + point) == b"OK", "cannot arm MiniLoader breakpoint")
        require(request(sock, "c").startswith((b"T05", b"S05")), "MiniLoader did not stop")
        regs = struct.unpack("<17I", bytes.fromhex(request(sock, "g").decode()))
        require(regs[15] == pc, "wrong MiniLoader PC")
        require(request(sock, "z" + point) == b"OK", "cannot clear MiniLoader breakpoint")
        if pc == BASE:
            compare(sock, BASE, image)
            compare(sock, 0x10080000, bytes(1024))
        elif pc == BASE + 0x23c:
            require(regs[0] == 0x10080000, "wrong MiniLoader vector base")
        else:
            compare(sock, 0x10080000, image[0x2dc:0x3bc] + bytes(800))
        if pc == BASE + 0x278:
            require(regs[13] == 0x63284014 and regs[16] & 255 == 0x92, "wrong MiniLoader IRQ stack")
    require(regs[13] == 0x632b4014 and regs[16] & 255 == 0xb3, "unexpected nonsecure Thumb state")
    compare(sock, 0x63001000, image[0x3bc:0xf478])
    return regs


def verify_mini(trace, secure):
    require(secure.count("Primary CPU switching to normal world boot") == 1 and "Panic" not in secure,
            "missing clean OP-TEE return")
    steps = re.findall(r"R15=([0-9a-f]{8})\nPSR=([0-9a-f]{8}) \S+ (.*)$", trace, re.M)
    path = (0, *range(0x20c, 0x28c, 4))
    require(trace.count("PSR=") == len(steps) == len(path), "incomplete MiniLoader trace")
    for offset, (pc, psr, mode) in zip(path, steps):
        irq = 0x26c <= offset <= 0x278
        require(int(pc, 16) == BASE + offset and mode == ("A NS irq32" if irq else "A NS svc32")
                and int(psr, 16) & 255 == (0x92 if irq else 0x93), "unexpected MiniLoader transition")


def run_mini(work, qemu, inputs):
    from check_rkbin import pinned
    image = pinned(inputs, "rk312xminiloaderall.bin")
    boot_monitor(work, image, lambda sock: mini_snapshot(sock, image), verify_mini,
                 qemu=qemu.resolve(), vectors=True)
    print("PASS OP-TEE to nonsecure MiniLoader, vectors, IRQ and SVC stacks, Thumb entry with FIQ unmasked")


def run(work, selector, *, clocks=False, relocate=False, sd_payload=None, single_bank=False):
    expected = load(selector)
    payload = expected if sd_payload is None else sd_payload
    require(payload == expected, "MiniLoader payload differs from verified U-Boot")
    snapshot, stack = boot_monitor(work, payload, reset_snapshot, verify_reset)
    print(f"PASS OP-TEE to {len(RESET_PATH)} stock ARM instructions in nonsecure SVC mode")
    if clocks or relocate:
        from stock_clocks import replay
        for offset in (4, 0x24, 0x34, None):
            cpu = replay(payload, snapshot, stack, stuck=offset)
        print("PASS simulated APLL/CPLL/GPLL lock waits, 300/400/594 MHz settings and initial global data")
        if relocate:
            from stock_relocation import exercise, linux_jump
            options = {"single_bank": True} if single_bank else {}
            exercise(cpu, payload, 0x33313043, **options)
            linux_jump(exercise(replay(payload, snapshot, stack), payload, 0x33313044, **options))
            layout_name = "one DRAM bank" if single_bank else "split DRAM"
            print(f"PASS two synthetic ROM IDs, {layout_name} and 2987 ARM relocations at 0x65949000")
            print("PASS isolated relocated Linux call, LR=0x6594eb34. Hardware callbacks stubbed, kernel not run.")
            return cpu
        else:
            print("Stopped before SoC identification. No physical clocks or Linux boot tested.")
    else:
        print("Stopped at board setup, SP=0x67ffff20. No peripheral setup or Linux boot.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("selector", type=Path)
    parser.add_argument("--clocks", action="store_true", help="continue board setup in Unicorn with simulated PLLs")
    parser.add_argument("--relocate", action="store_true", help="continue clock setup through U-Boot relocation")
    parser.add_argument("--mini", type=Path, nargs=2, metavar=("QEMU", "RKBIN_INPUTS"))
    options = parser.parse_args()
    if options.mini:
        run_mini(options.work, *options.mini)
    run(options.work, options.selector, clocks=options.clocks, relocate=options.relocate)
