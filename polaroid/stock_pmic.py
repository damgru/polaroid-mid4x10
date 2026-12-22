"""Run the relocated 2015 PMIC and fuel gauge selectors with synthetic I2C."""
import struct

from check_sd_selector import load
from check_stock import require
from stock_clocks import CRU, TAG
from stock_relocation import DEST, NEW_GD, expected_image


def fallback(selector, tree, *, stock=False):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
    from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1, UC_ARM_REG_R2 as R2,
                                   UC_ARM_REG_R9 as R9, UC_ARM_REG_LR as LR, UC_ARM_REG_SP as SP, UC_ARM_REG_PC as PC)

    vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    vm.mem_map(DEST, 0xb0000)
    vm.mem_write(DEST, bytes(expected_image(load(selector))))
    fdt = 0x65000000
    vm.mem_map(fdt, 0x800000)
    vm.mem_write(fdt, tree)
    vm.mem_write(NEW_GD + 0x50, struct.pack("<I", fdt))
    vm.reg_write(R9, NEW_GD)
    vm.reg_write(SP, 0x65700000)
    probes, clocks, lookups, messages = [], [], [], []

    def step(cpu, pc, size, offset):
        a, b, c = (cpu.reg_read(reg) for reg in (R0, R1, R2))
        if offset == 0x2d018:
            require(a == fdt, "unexpected loader FDT")
            lookups.append(bytes(cpu.mem_read(c, 48)).split(b"\0")[0])
            return  # Run U-Boot's own FDT search.
        if offset == 0x1be94:
            messages.append(bytes(cpu.mem_read(a, 64)).split(b"\0")[0])
        elif offset == 0x22988:
            require(a == 200000, "unexpected I2C bus speed")
        else:
            probes.append(a)
        # Model no ACK at RK818. No MMIO mapping for physical I2C.
        cpu.reg_write(R0, -1 if offset == 0x2291c else 0)
        cpu.reg_write(PC, cpu.reg_read(LR))

    def clock(cpu, access, addr, size, value, unused):
        require(size == 4, "unexpected clock transfer")
        if access == UC_MEM_READ:
            require(addr in (TAG, CRU + 4), "unexpected clock read")
            cpu.mem_write(addr, struct.pack("<I", 0x3136 if addr == TAG else 0x1441))
        else:
            clocks.append((addr - CRU, value))

    for offset in (0x2d018, 0x1be94, 0x22988, 0x2291c):
        vm.hook_add(UC_HOOK_CODE, step, offset, begin=DEST + offset, end=DEST + offset)
    for page in (CRU, TAG & ~4095):
        vm.mem_map(page, 4096)
        vm.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, clock, begin=page, end=page + 4095)
    vm.emu_start(DEST + 0x10ca0, DEST + 0x10cb0, count=40000000)
    require(vm.reg_read(PC) == DEST + 0x10cb0 and vm.reg_read(R0) == 0, "power callbacks incomplete")
    require(lookups == b"""ricoh,ricoh619 act,act8846 rockchip,rk808 rockchip,rk818 rt,rt5025
                       rt,rt5036 act,act8931 gpio-poweroff cw201x rk30-adc-battery""".split(),
            "unexpected PMIC or fuel gauge selector")
    require(probes == ([0x1c] if stock else []) and b"No pmic detect.\n" in messages,
            "unexpected PMIC probe path")
    require(clocks == [(0x40, 0x10000), (0, 0x7fff304b), (4, 0x11ff1041), (8, 0),
                       (0x44, 0x9f0000), (0x48, 0x3f0013), (0x44, 0xdf000300),
                       (0x48, 0x73001100), (0x40, 0x10001)], "unexpected fallback APLL sequence")
    return clocks
