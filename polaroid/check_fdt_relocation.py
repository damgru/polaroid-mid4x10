"""Run a pinned private U-Boot FDT relocation in isolated ARM memory."""
import argparse
import hashlib
from pathlib import Path
import struct

from check_sd_selector import BASE, BUILD, load
from check_stock import read_local, require
from qemu_external import BOOT_RD_SIZE, INITRD, STACK, modeled_layout

TOP = BASE + (128 << 20)
LMB = BASE + 0x100000
ARGS = LMB + 256
SOURCE = BASE + 0x108000
STOP = BASE + 0xff000


def relocate(payload, tree, *, stack=STACK, move=False, ramdisk_size=BOOT_RD_SIZE):
    require(hashlib.sha256(payload).hexdigest() == BUILD, "unsupported loader")
    require(40 <= len(tree) <= 0x20000 and
            tree[:8] == struct.pack(">II", 0xd00dfeed, len(tree)), "invalid FDT")
    expected = modeled_layout(stack, move=move, tree_size=len(tree), ramdisk_size=ramdisk_size)
    from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_BLOCK,
                         UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC)
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR)

    vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    vm.mem_map(BASE, 0x100000, UC_PROT_READ | UC_PROT_EXEC)
    vm.mem_write(BASE, payload)
    vm.mem_map(LMB, 4096, UC_PROT_READ | UC_PROT_WRITE)
    vm.mem_map(SOURCE, 0x20000, UC_PROT_READ)
    vm.mem_write(SOURCE, tree)
    vm.mem_write(ARGS, struct.pack("<II", SOURCE, len(tree)))
    vm.mem_map(0x63800000, TOP - 0x63800000, UC_PROT_READ | UC_PROT_WRITE)
    # 32-bit struct lmb_region, nine entries, one memory bank, two exclusions.
    guard = stack - 65536
    vm.mem_write(LMB, struct.pack("<4I", 1, 0, BASE, TOP - BASE))
    vm.mem_write(LMB + 80, struct.pack("<6I", 2, 0, BASE, 56 << 20, guard, TOP - guard))
    vm.reg_write(UC_ARM_REG_SP, stack)
    calls = []

    # No fdt_high override, modeled bootm map. Suppress console and
    # the final global working-FDT update after pointer writeback.
    stubs = {0x1ba54: 0, 0x1d4e8: TOP - BASE, 0x1d45c: BASE,
             0x1be94: 0, 0x1be54: 0, 0x154ac: 0}

    def step(cpu, address, size, unused):
        off = address - BASE
        if off in stubs:
            if off == 0x1ba54:
                require(vm.mem_read(cpu.reg_read(UC_ARM_REG_R0), 9) == b"fdt_high\0", "wrong environment key")
            cpu.reg_write(UC_ARM_REG_R0, stubs[off])
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
        elif off in (0x29db8, 0x2d82c):
            calls.append(off)

    vm.hook_add(UC_HOOK_BLOCK, step)

    def call(offset, *args):
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            vm.reg_write(reg, value)
        vm.reg_write(UC_ARM_REG_LR, STOP)
        vm.emu_start(BASE + offset, STOP, timeout=2_000_000, count=500000)
        require(vm.reg_read(UC_ARM_REG_PC) == STOP and vm.reg_read(UC_ARM_REG_SP) == stack,
                "incomplete loader call")
        return vm.reg_read(UC_ARM_REG_R0)

    ramdisk = call(0x29db8, LMB, ramdisk_size, 4096, TOP) if move else INITRD
    require(call(0x1dc58, LMB, ARGS, ARGS + 4) == 0, "FDT relocation failed")
    address, length = struct.unpack("<II", vm.mem_read(ARGS, 8))
    require(calls == [0x29db8] * (1 + int(move)) + [0x2d82c], "unexpected allocation path")
    require((address, ramdisk) == expected and length == len(tree) + 12288, "layout mismatch")
    result = bytes(vm.mem_read(address, length))
    require(result[:8] == struct.pack(">II", 0xd00dfeed, length) and
            result[8:len(tree)] == tree[8:], "FDT contents changed")
    return address, ramdisk, result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("loader", type=Path)
    parser.add_argument("dtb", type=Path)
    args = parser.parse_args()
    code = load(args.loader)
    blob = read_local(args.dtb, 0x20000)
    for moved in (False, True):
        start, rd, padded = relocate(code, blob, move=moved)
        print(f"FDT {start:#x} ({len(padded)} bytes), ramdisk {rd:#x}")
