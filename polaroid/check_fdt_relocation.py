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


def linux_entry(vm, stack, tree_size, ramdisk_size, move, address, ramdisk,
                packed, result, stubs, initial_lmb):
    """Replay the stock bootrk tail in the same private Unicorn VM as the FDT fixups."""
    from unicorn import UC_HOOK_BLOCK, UC_PROT_READ, UC_PROT_EXEC
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4,
                                   UC_ARM_REG_R7, UC_ARM_REG_R11, UC_ARM_REG_PC,
                                   UC_ARM_REG_LR, UC_ARM_REG_CPSR)
    from qemu_external import ENTRY

    header, images = LMB + 320, stack + 0x130
    vm.mem_write(images + 0x90, initial_lmb)
    vm.mem_write(images + 0x6c, struct.pack("<II", SOURCE, tree_size))
    vm.mem_write(header + 0x10, struct.pack("<I", ramdisk_size))
    vm.reg_write(UC_ARM_REG_R4, header)
    vm.reg_write(UC_ARM_REG_R11, INITRD)
    # bootrk overrides the Android header's load addresses before storage I/O.
    vm.emu_start(BASE + 0x185ec, BASE + 0x185f8, count=4)
    require(vm.reg_read(UC_ARM_REG_PC) == BASE + 0x185f8, "missing bootrk load addresses")
    vm.reg_write(UC_ARM_REG_R7, 0)  # normal branch after setting bootargs
    # Stub progress reporting, interrupts and cache shutdown, not the jump.
    stubs.update({0x10d2c: 0, 0x295a0: 0, 0x734: 0})
    seen = []

    def step(cpu, pc, size, unused):
        off = pc - BASE
        if off == 0x1d518:
            # Replace only the bulk copy of the modeled ramdisk, not its allocation.
            require(move and (cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1),
                              cpu.reg_read(UC_ARM_REG_R2)) == (ramdisk, INITRD, ramdisk_size)
                    and INITRD + ramdisk_size <= TOP, "wrong bootrk ramdisk copy")
            cpu.mem_write(ramdisk, bytes(cpu.mem_read(INITRD, ramdisk_size)))
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
            seen.append(off)
        if off == 0x1e064:
            require(cpu.reg_read(UC_ARM_REG_R0) == images and
                    cpu.reg_read(UC_ARM_REG_R1) == address, "unexpected final FDT address")
            # Repeat exactly the same pre-setup guest edits as the isolated relocation.
            capacity = tree_size + 12288
            require(cpu.mem_read(address, 8) == struct.pack(">II", 0xd00dfeed, capacity),
                    "wrong bootrk allocation")
            cpu.mem_write(address + 8, packed[8:].ljust(capacity - 8, b"\0"))
        if off in (0x5ce8, 0x1db18, 0x1dc58, 0x1e064, 0x5a94, 0x5b28):
            seen.append(off)

    vm.hook_add(UC_HOOK_BLOCK, step)
    # Invalidate blocks translated before this second observer existed.
    vm.ctl_remove_cache(BASE, BASE + 0x40000)
    vm.mem_map(ENTRY, 4096, UC_PROT_READ | UC_PROT_EXEC)
    vm.emu_start(BASE + 0x18b18, ENTRY, timeout=2_000_000, count=5_000_000)
    path = [0x5ce8, 0x1db18] + ([0x1d518] if move else []) + [0x1dc58, 0x1e064, 0x5a94, 0x5b28]
    require(seen == path,
            "incomplete bootrk Linux path")
    require(vm.mem_read(images + 0x74, 8) == struct.pack("<II", ramdisk, ramdisk + ramdisk_size),
            "bootrk moved the initrd unexpectedly")
    require(vm.mem_read(address, len(result)) == result, "bootrk changed final FDT")
    regs = tuple(vm.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                          UC_ARM_REG_LR, UC_ARM_REG_PC))
    require(regs == (0, 3066, address, BASE + 0x5b34, ENTRY) and
            not vm.reg_read(UC_ARM_REG_CPSR) & 0x20, "wrong bootrk ARM Linux handoff")
    return regs


def relocate(payload, tree, *, stack=STACK, move=False, ramdisk_size=BOOT_RD_SIZE,
             prepare=None, memory_mib=1024, stale=False, parameter=None, excluded=None, storage=None, on_entry=None):
    require(hashlib.sha256(payload).hexdigest() == BUILD, "unsupported loader")
    require(40 <= len(tree) <= 0x20000 and
            tree[:8] == struct.pack(">II", 0xd00dfeed, len(tree)), "invalid FDT")
    require(excluded is None or prepare is not None, "DRAM exclusion requires FDT setup")
    require(not stale or prepare is not None, "stale control requires FDT setup")
    require(storage is None or parameter is not None, "storage replay requires PARM")
    require(parameter is None or (prepare is not None and not stale and memory_mib == 1024),
            "SD arguments require normal 1 GiB setup")
    require(on_entry is None or prepare is not None, "entry replay requires FDT setup")
    replay = False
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
    initial_lmb = bytes(vm.mem_read(LMB, 160))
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
                require(key in (b"fdt_high", b"bootargs", b"ethaddr", b"usbethaddr", b"fbt_sn#") or
                        (replay and key in (b"machid", b"initrd_high")),
                        "wrong environment key")
                if key == b"initrd_high" and not move:
                    value = LMB + 3040
                    cpu.mem_write(value, b"ffffffff\0")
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
        if on_entry is not None:
            replay = True
            require(call(0x10be4) == 0, "board descriptor setup failed")
            on_entry(linux_entry(vm, stack, len(tree), ramdisk_size, move, address,
                                 ramdisk, packed, result, stubs, initial_lmb))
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
