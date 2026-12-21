"""Continue the QEMU reset snapshot in Unicorn with a private register model."""
import hashlib
import struct

from check_sd_selector import BASE, BUILD
from check_stock import require

CRU = 0x20000000
TAG = 0x20008300
GD = 0x67ffff28


def expected_io():
    # 24 MHz reference, integer mode. The middle PLL (DDR) stays untouched.
    arm = [(0x44, 0x009f0000), (0x48, 0x003f0013), (TAG - CRU, None),
           (0x44, 0xdf000300), (0x48, 0x73001100)]
    general = [(TAG - CRU, None), (0x6c, 0xf31f1103), (0x4c, 0xdf004300),
               (0xcc, 0x001f0003), (0xc4, 0x1f000003)]
    events = []
    for index, fb, ref, post1, post2, callback in (
            (0, 75, 1, 3, 2, arm), (2, 200, 6, 2, 1, []), (3, 99, 2, 2, 1, general)):
        offset = index * 16
        mode = 1 << (index * 4)
        events.extend([(0x40, mode << 16), (offset, 0x7fff0000 | post1 << 12 | fb),
                       (offset + 4, 0x11ff1000 | post2 << 6 | ref), (offset + 8, 0),
                       (offset + 4, None), (offset + 4, None), *callback,
                       (0x40, mode << 16 | mode)])
    return events


def replay(payload, regs, stack, *, stuck=None):
    require(hashlib.sha256(payload).hexdigest() == BUILD and len(regs) == 17 and regs[16] & 255 == 0x93 and
            regs[13:16] == (GD - 8, BASE + 0x77c, BASE + 0xf08) and regs[8] == GD and len(stack) == 224 and
            stack[:8] == struct.pack("<II", regs[12], BASE + 0x534), "unexpected reset snapshot")
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
                                   UC_ARM_REG_CPSR)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    cpu.mem_map(BASE, 0x100000)
    cpu.mem_write(BASE, payload)
    cpu.mem_map(0x67ff0000, 0x10000)
    cpu.mem_write(GD - 8, stack)
    cpu.reg_write(UC_ARM_REG_CPSR, regs[16])
    for index, value in enumerate(regs[:13]):
        cpu.reg_write(UC_ARM_REG_R0 + index, value)
    cpu.reg_write(UC_ARM_REG_SP, regs[13])
    cpu.reg_write(UC_ARM_REG_LR, regs[14])
    cpu.reg_write(UC_ARM_REG_PC, regs[15])
    return configure(cpu, stuck=stuck)


def configure(cpu, *, stuck=None):
    """Run from the existing board setup state, preserving the interrupt masks."""
    from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
    from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R9

    require(cpu.reg_read(UC_ARM_REG_PC) == BASE + 0xf08, "unexpected clock setup entry")
    cpu.mem_map(CRU, 4096)
    cpu.mem_map(TAG & ~4095, 4096)
    events = []
    polls = {}
    cleared = []

    def global_write(uc, access, addr, size, value, _):
        if uc.reg_read(UC_ARM_REG_PC) == BASE + 0x58a0:
            cleared.append((addr, size, value))

    cpu.hook_add(UC_HOOK_MEM_WRITE, global_write, begin=GD, end=GD + 215)

    def io(uc, access, addr, size, value, _):
        require(size == 4, "unexpected access width")
        offset = addr - CRU
        events.append((offset, None if access == UC_MEM_READ else value))
        if access == UC_MEM_READ:
            if addr == TAG:
                value = 0x3136
            else:
                require(offset in (4, 0x24, 0x34), "unexpected PLL read")
                polls[offset] = polls.get(offset, 0) + 1
                value = struct.unpack("<I", uc.mem_read(addr, 4))[0] & 0xffff
                if polls[offset] >= 2 and offset != stuck:
                    value |= 0x400
            uc.mem_write(addr, struct.pack("<I", value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, io, begin=CRU, end=CRU + 4095)
    grf = TAG & ~4095
    hook = cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, io, begin=grf, end=grf + 4095)
    cpu.emu_start(BASE + 0xf08, BASE + 0x8fc, count=5000)
    pc = cpu.reg_read(UC_ARM_REG_PC)
    expected = expected_io()
    if stuck is not None:
        # Bound the observation, not the firmware's much longer timeout.
        first = expected.index((stuck, None))
        require(BASE + 0xb24 <= pc <= BASE + 0xb34 and not cleared and
                events[:first] == expected[:first] and len(events) >= first + 100 and
                all(event == (stuck, None) for event in events[first:]), "PLL wait escaped")
        return
    require(events == expected, "unexpected clock operations")
    require(pc == BASE + 0x8fc and cpu.reg_read(UC_ARM_REG_R9) == GD, "missing early board callback")
    require(cleared == [(addr, 4, 0) for addr in range(GD, GD + 216, 4)], "incomplete global data reset")
    data = bytearray(216)
    struct.pack_into("<I", data, 0x3c, 0xa6edc)
    require(cpu.mem_read(GD, 216) == data, "unexpected initial monitor length or global data")
    # Later board code uses the same GRF page for USB PHY status.
    cpu.hook_del(hook)
    return cpu
