"""Private, read-only PARM compatibility test with a pinned ARM U-Boot in Unicorn."""
import hashlib
import struct

from check_sd_selector import BASE, BUILD, headers
from check_stock import require
from recover_boot_regions import BLOCK, FW_BASE, NAMES, STARTS
from loader_cmdline import command

GET_PARAM, CHECK_PARAM, CHECK_CRC, PARSE_PARAM = 0x8be0, 0x8b60, 0x6194, 0x8c70
BOOT_INFO = 0x4aa74
# Only normal storage selection, read, parameter handling and associated library routines.
CODE = ((0x109a0, 0x10a14), (0x10a80, 0x10a90), (0x10b1c, 0x10b50), (0xfa68, 0xfa74),
        (0xf534, 0xf660), (0xf810, 0xf878), (0x1077c, 0x107bc),
        (0x8814, 0x9408), (0x6194, 0x61e8), (0x2af18, 0x2c300))


def probe(payload, sectors, *, stock=True):
    """Return parsed CMDLINE, or None if testing selection with no SD card."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_BLOCK, UC_PROT_READ, UC_PROT_WRITE, UC_PROT_EXEC
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR)
    REGS = UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
    require(hashlib.sha256(payload).hexdigest() == BUILD, "unsupported loader")
    present = sectors is not None
    if present:
        require(len(sectors) == 128 * BLOCK, "expected 128 PARM sectors")
        expected = command(sectors[:4096], original=stock)
    vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    rw = UC_PROT_READ | UC_PROT_WRITE
    vm.mem_map(BASE, 0x45000, UC_PROT_READ | UC_PROT_EXEC)
    vm.mem_map(BASE + 0x45000, 0x13b000, rw)
    vm.mem_map(0x20008000, 4096, rw)  # Simulated GRF
    vm.mem_write(BASE, payload)
    stack, stop, buf = BASE + 0xff000, BASE + 0x44000, BASE + 0x100000
    vm.reg_write(UC_ARM_REG_SP, stack)
    reads, phases, events, devices = [], [], [], []

    def word(off):
        return struct.unpack("<I", vm.mem_read(BASE + off, 4))[0]

    def step(v, address, length, _):
        off = address - BASE
        if off in (GET_PARAM, CHECK_PARAM, CHECK_CRC, PARSE_PARAM):
            phases.append(off)
        if off == 0x1077c:
            require(tuple(v.reg_read(r) for r in REGS[:3]) == (0, buf, 128), "wrong logical PARM request")
        if any(lo <= off < hi for lo, hi in CODE):
            return
        a, b, c, d = (v.reg_read(r) for r in REGS)
        result = 0
        if off == 0xf4ac:  # Controller initialization
            devices.append(a)
            result = int(not present and a == 0)
        elif off == 0xeb2c:  # Physical reads only, same SD marker as check_sd_selector.
            reads.append((a, b, c))
            if (b, c) == (64, 4):
                require(a == (0 if present else 2), "unexpected media identification")
                v.mem_write(d, headers()[2 if present else 0])
            else:
                require(present and (a, b, c, d) == (0, FW_BASE, 128, buf), "unexpected SD geometry")
                v.mem_write(d, sectors)
        elif off == 0x1d1f4:  # memalign
            require((a, b) == (64, 524288), "unexpected allocation")
            result = buf
            events.append("alloc")
        elif off == 0x1c480:  # free
            require(a == buf, "unexpected release")
            events.append("free")
        elif off not in (0xecdc, 0x1b68, 0x10970, 0x1be94):  # Capacity, pins, flash info, console.
            raise ValueError(f"unexpected call during PARM test at {off:#x}")
        v.reg_write(UC_ARM_REG_R0, result)
        v.reg_write(UC_ARM_REG_PC, v.reg_read(UC_ARM_REG_LR))

    vm.hook_add(UC_HOOK_BLOCK, step)

    def call(off, *args):
        for r, value in zip(REGS, args):
            vm.reg_write(r, value)
        vm.reg_write(UC_ARM_REG_LR, stop)
        vm.emu_start(BASE + off, stop, timeout=3000000, count=1500000)
        require(vm.reg_read(UC_ARM_REG_PC) == stop and vm.reg_read(UC_ARM_REG_SP) == stack,
                "incomplete loader call")
        return vm.reg_read(UC_ARM_REG_R0)

    require(call(0x109a0) == 0 and call(0x10b1c) == 0, "storage init or boot mode")
    if not present:
        require(call(0x10a80) == 2 and devices == [0, 2] and word(0x83788) == 0
                and reads == [(2, 64, 4)] and not phases and not events, "absent SD control")
        print("absent SD: simulated eMMC selected. Stopped before PARM.")
        return None
    require(call(0x10a80) == 4 and devices == [0] and word(0x83788) == 1, "expected normal SD")
    require(call(0x9374) == 0, "load_disk_partitions failed")
    require(reads == [(0, 64, 4), (0, FW_BASE, 128)], "unexpected sector reads")
    require(events == ["alloc", "free"], "scratch mismatch")
    require(phases == [GET_PARAM, CHECK_PARAM, CHECK_CRC, PARSE_PARAM], "missing loader phase")
    line = bytes(vm.mem_read(BASE + BOOT_INFO + 0x30, 1024)).split(b"\0")[0]
    require(line == expected, "unexpected parsed CMDLINE")
    require(word(BOOT_INFO + 0x10070) == len(NAMES), "partition count")
    for idx, name in enumerate(NAMES):
        key = BASE + 0x180000 - 128
        vm.mem_write(key, name + b"\0")
        part = call(0x9320, key)  # get_disk_partition
        require(part == BASE + BOOT_INFO + 0x10074 + 80 * idx, "partition lookup")
        start, size = struct.unpack("<II", vm.mem_read(part, 8))
        require(start + FW_BASE == STARTS[idx], "partition LBA")
        if idx + 1 < len(NAMES):
            require(size == STARTS[idx + 1] - STARTS[idx], "fixed partition size")
    print("stock" if stock else "android", "normal SD: LBA 8192 count 128, CRC+parser passed,"
          " CMDLINE matched, 13 starts and 12 fixed sizes verified")
    return line
