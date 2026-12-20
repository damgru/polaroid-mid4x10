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
LEGACY = "initrd=0x62000000,0x00800000"


def relocate(payload, tree, *, stack=STACK, move=False, ramdisk_size=BOOT_RD_SIZE,
             prepare=None, memory_mib=1024, stale=False, parameter=None, excluded=None, storage=None):
    require(hashlib.sha256(payload).hexdigest() == BUILD, "unsupported loader")
    require(40 <= len(tree) <= 0x20000 and
            tree[:8] == struct.pack(">II", 0xd00dfeed, len(tree)), "invalid FDT")
    require(excluded is None or prepare is not None, "DRAM exclusion requires FDT setup")
    require(not stale or prepare is not None, "stale control requires FDT setup")
    require(storage is None or parameter is not None, "storage replay requires PARM")
    require(parameter is None or (prepare is not None and not stale and memory_mib == 1024),
            "SD arguments require normal 1 GiB setup")
    extra_args = ""
    expected = modeled_layout(stack, move=move, tree_size=len(tree), ramdisk_size=ramdisk_size)
    from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_BLOCK,
                         UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC)
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_R9, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR)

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
    heap = LMB + 3072

    # No fdt_high override, modeled bootm map. Suppress console and
    # the final global working-FDT update after pointer writeback.
    stubs = {0x1ba54: 0, 0x1d4e8: TOP - BASE, 0x1d45c: BASE,
             0x1be94: 0, 0x1be54: 0, 0x154ac: 0}

    def step(cpu, address, size, unused):
        off = address - BASE
        if off in stubs:
            value = stubs[off]
            if off == 0x1ba54:
                key = bytes(vm.mem_read(cpu.reg_read(UC_ARM_REG_R0), 16)).split(b"\0")[0]
                require(key in (b"fdt_high", b"bootargs", b"ethaddr", b"usbethaddr", b"fbt_sn#"),
                        "wrong environment key")
                if key == b"bootargs" and extra_args:
                    value = LMB + 2048
                    cpu.mem_write(value, extra_args.encode("ascii") + b"\0")
            cpu.reg_write(UC_ARM_REG_R0, value)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
        elif off in (0x1c6b0, 0x1c480):
            # Single bounded scratch allocation for the loader's strdup.
            arg = cpu.reg_read(UC_ARM_REG_R0)
            require((off == 0x1c6b0 and 0 < arg <= 1024) or (off == 0x1c480 and arg == heap),
                    "unexpected loader heap access")
            calls.append(off)
            cpu.reg_write(UC_ARM_REG_R0, heap)
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
        elif off in (0x29db8, 0x2d82c, 0x16670, 0x5978, 0x16b18, 0x164a4):
            calls.append(off)

    vm.hook_add(UC_HOOK_BLOCK, step)

    def call(offset, *args):
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            vm.reg_write(reg, value)
        vm.reg_write(UC_ARM_REG_LR, STOP)
        vm.emu_start(BASE + offset, STOP, timeout=2_000_000, count=5_000_000)
        require(vm.reg_read(UC_ARM_REG_PC) == STOP and vm.reg_read(UC_ARM_REG_SP) == stack,
                "incomplete loader call")
        return vm.reg_read(UC_ARM_REG_R0)

    if prepare is not None:
        require(memory_mib in (512, 1024), "unsupported RAM bank")
        images, gd, bd = LMB + 512, LMB + 1024, LMB + 1280
        vm.reg_write(UC_ARM_REG_R9, gd)
        vm.mem_write(gd, struct.pack("<I", bd))
        banks = [(BASE, memory_mib << 20)]
        if excluded is not None:
            # The split must already be present in the earlier firmware handoff.
            start, size = excluded
            end = BASE + (memory_mib << 20)
            require(TOP <= start < start + size < end and not (start | size) & 4095,
                    "invalid DRAM exclusion above loader workspace")
            banks = [(BASE, start - BASE), (start + size, end - start - size)]
        # DDR parameters precede legacy ramdisk loading. The stock ARM
        # routine reads separate u64 base/size arrays and writes bd itself.
        params = 0x62000000
        record = struct.pack("<II", len(banks), 0)
        record += b"".join(struct.pack("<Q", value) for column in zip(*banks) for value in column)
        vm.mem_map(params, 4096, UC_PROT_READ)
        vm.mem_write(params, record)
        expected_bd = struct.pack("<II", BASE, TOP - BASE)
        expected_bd += b"".join(struct.pack("<QQ", *bank) for bank in banks) + bytes(16)
        vm.mem_write(bd + 0x48, b"\xa5" * len(expected_bd))
        call(0x1a60)
        vm.mem_unmap(params, 4096)
        require(vm.mem_read(bd + 0x48, len(expected_bd)) == expected_bd,
                "unexpected stock DRAM bank handoff")

    ramdisk = call(0x29db8, LMB, ramdisk_size, 4096, TOP) if move else INITRD
    require(call(0x1dc58, LMB, ARGS, ARGS + 4) == 0, "FDT relocation failed")
    address, length = struct.unpack("<II", vm.mem_read(ARGS, 8))
    require(calls == [0x29db8] * (1 + int(move)) + [0x2d82c], "unexpected allocation path")
    require((address, ramdisk) == expected and length == len(tree) + 12288, "layout mismatch")
    result = bytes(vm.mem_read(address, length))
    require(result[:8] == struct.pack(">II", 0xd00dfeed, length) and
            result[8:len(tree)] == tree[8:], "FDT contents changed")
    if prepare is not None:
        # Apply guest-specific DT edits before the stock image_setup_libfdt.
        # fdtput packs the blob, so restore the original allocation capacity.
        packed = prepare(result)
        require(56 <= len(packed) <= length and packed[:8] == struct.pack(">II", 0xd00dfeed, len(packed))
                and packed[40:56] == bytes(16), "expected packed guest tree without reservations")
        vm.mem_write(address, (result[:8] + packed[8:]).ljust(length, b"\0"))
        vm.mem_write(images + 0x74, struct.pack("<II", ramdisk, ramdisk + ramdisk_size))
        # Normal boot calls the legacy parameter filter before fdt_chosen.
        # The negative control deliberately skips it.
        extra_args = LEGACY
        if parameter is not None:
            from loader_cmdline import sd_arguments
            calls.clear()
            extra_args = sd_arguments(vm, parameter, ramdisk, ramdisk_size, stack, gd, storage=storage)
            require(calls == [0x1c6b0, 0x1c480], "missing ARM argument filter")
        elif not stale:
            boot_info = LMB + 1536
            vm.mem_write(boot_info + 0x30, LEGACY.encode("ascii") + b"\0")
            calls.clear()
            call(0xa624, boot_info, ramdisk, ramdisk_size)
            require(calls == [0x1c6b0, 0x1c480], "missing loader command-line copy")
            filtered = bytes(vm.mem_read(boot_info + 0x30, 128)).split(b"\0")[0]
            require(not filtered, "unexpected initrd argument filter result")
            extra_args = filtered.decode("ascii")
        calls.clear()
        require(call(0x1e064, images, address, 0, LMB) == 0, "FDT setup failed")
        require(calls == [0x16670, 0x5978, 0x16b18, 0x164a4], "unexpected setup path")
        total, = struct.unpack(">I", vm.mem_read(address + 4, 4))
        require(128 < total <= length, "setup exceeded allocation")
        result = bytes(vm.mem_read(address, total))
        require(result[40:88] == struct.pack(">6Q", address, total - 128, ramdisk, ramdisk_size, 0, 0),
                "wrong FDT or ramdisk reservation")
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
