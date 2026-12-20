"""Replay the private RK3126 MMC slot setup and card detect callback in RAM."""
import os
from pathlib import Path
import struct
import subprocess
import unittest

from check_radio import cells
from stock_kernel import decompress, kernel_symbols, matched_kernel


FILES = ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY")


@unittest.skipUnless(all(os.getenv(k) for k in FILES), "requires private matched images and Unicorn")
class StockDetectTest(unittest.TestCase):
    def test_sd_gpio(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_R3 as R3,
                                       UC_ARM_REG_R4 as R4, UC_ARM_REG_R5 as R5,
                                       UC_ARM_REG_LR as LR, UC_ARM_REG_SP as SP, UC_ARM_REG_PC as PC)

        dtb, boot, recovery = (Path(os.environ[k]) for k in FILES)
        raw = decompress(matched_kernel(dtb, boot, recovery))
        symbols = kernel_symbols(raw)
        _, base = next(symbols)
        sym = dict(symbols)
        sd = "/rksdmmc@10214000"
        props = subprocess.check_output(["fdtget", "-p", dtb, sd]).split()
        bank, pin, flags = cells(dtb, sd, "cd-gpios")
        self.assertEqual((bank,), cells(dtb, "/pinctrl@20008000/gpio2@20084000", "phandle"))
        self.assertEqual((pin, flags), (3, 0))
        gpio = 64 + pin

        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.mem_map(base, 16 << 20)
        vm.mem_write(base, raw)
        mmc, host, dev, node, board, done = range(0x10000, 0x16000, 4096)
        vm.mem_map(mmc, 0x8000)
        vm.mem_map(0xfed10000, 4096)  # GRF writes stay in simulated RAM.

        def put(ptr, val):
            vm.mem_write(ptr, struct.pack("<I", val))

        def word(ptr):
            return struct.unpack("<I", vm.mem_read(ptr, 4))[0]

        def name(ptr):
            return bytes(vm.mem_read(ptr, 48)).split(b"\0")[0]

        put(sym[b"rockchip_soc_id"], 0x31260000)
        put(mmc + 0x3c4, host)
        put(host + 0x134, mmc)
        put(host + 0x110, dev)
        put(host + 0x114, board)
        put(dev + 0x13c, node)

        hooks = {sym[n]: n for n in b"""of_find_property register_pm_notifier of_get_named_gpio_flags
                 __gpio_to_irq devm_request_threaded_irq irq_set_irq_wake mmc_gpio_get_cd
                 __gpio_get_value msleep irq_set_irq_type dw_mci_ctrl_reset _raw_spin_lock_bh
                 _raw_spin_unlock_bh _clear_bit _set_bit""".split()}
        irq = 321  # Synthetic IRQ, independent of the Linux allocation order.
        events = []

        def intercept(cpu, pc, size, data):
            if pc not in hooks:
                return
            fn = hooks[pc]
            a, b, c, d = (cpu.reg_read(reg) for reg in (R0, R1, R2, R3))
            result = 0
            if fn == b"of_find_property":
                self.assertEqual(a, node)
                result = int(name(b) in props)
            elif fn == b"of_get_named_gpio_flags":
                self.assertEqual((a, name(b), c, d), (node, b"cd-gpios", 0, 0))
                result = gpio
            elif fn == b"__gpio_to_irq":
                self.assertEqual(a, gpio)
                result = irq
            elif fn == b"devm_request_threaded_irq":
                self.assertEqual((b, d), (irq, sym[b"dw_mci_gpio_cd_irqt"]))
                events.append(name(word(cpu.reg_read(SP) + 4)))
            elif fn == b"mmc_gpio_get_cd":
                result = 0xffffffff  # No generic descriptor.
            elif fn == b"__gpio_get_value":
                self.assertEqual(a, gpio)
                result = next(samples)
                events.append(result)
            elif fn == b"msleep":
                self.assertEqual(a, 10)
            cpu.reg_write(R0, result)
            cpu.reg_write(PC, cpu.reg_read(LR))

        vm.hook_add(UC_HOOK_CODE, intercept)
        vm.reg_write(SP, 0x18000)
        vm.reg_write(R4, mmc)
        vm.reg_write(R5, host)
        # Only the property and IRQ portion of the pinned init_slot.
        init = sym[b"dw_mci_init_slot"]
        vm.emu_start(init + 0xf4, init + 0x274, count=256)
        self.assertEqual(vm.reg_read(PC), init + 0x274)
        self.assertEqual(events, [b"dw_mci_cd"])
        self.assertEqual(word(mmc + 0x3d0), gpio)
        for level in (1, 0):
            events.clear()
            samples = iter([level, level])
            vm.reg_write(R0, mmc)
            vm.reg_write(LR, done)
            vm.emu_start(sym[b"dw_mci_get_cd"], done, count=256)
            self.assertEqual(vm.reg_read(PC), done)
            self.assertEqual(events, [level, level])
            self.assertEqual(vm.reg_read(R0), 1 - level)
