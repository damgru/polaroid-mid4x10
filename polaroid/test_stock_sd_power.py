"""Run stock MMC power transitions with emulated slot 0 and no board callback."""
import os
from pathlib import Path
import struct
import unittest

from check_radio import cells
from stock_kernel import decompress, kernel_symbols, matched_kernel


FILES = ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY")


@unittest.skipUnless(all(os.getenv(k) for k in FILES), "needs private matched images and Unicorn")
class StockPowerTest(unittest.TestCase):
    def test_sd_pin_states(self):
        tree = Path(os.environ["STOCK_DTB"])
        sd = "/rksdmmc@10214000"
        group = "/pinctrl@20008000/gpio1_sdmmc0/"
        self.assertEqual(cells(tree, sd, "num-slots"), (1,))
        self.assertEqual(cells(tree, group + "sdmmc0-pwren", "rockchip,pins"), (0x1b61,))
        default = tuple(group + "sdmmc0-" + n for n in ("clk", "cmd", "dectn", "bus-width4"))
        self.assertEqual(cells(tree, sd, "pinctrl-0"), tuple(cells(tree, n, "phandle")[0] for n in default))
        self.assertEqual([x for n in default for x in cells(tree, n, "rockchip,pins")],
                         [0x1c01, 0x1b71, 0x1c11, 0x1c21, 0x1c31, 0x1c41, 0x1c51])
        idle = group + "sdmmc0_gpio"
        self.assertEqual(cells(tree, sd, "pinctrl-1"), cells(tree, idle, "phandle"))
        self.assertIn(0x1b60, cells(tree, idle, "rockchip,pins"))

    def test_power_cycle(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_SP as SP, UC_ARM_REG_PC as PC, UC_ARM_REG_LR as LR)

        raw = decompress(matched_kernel(*(Path(os.environ[k]) for k in FILES)))
        symbols = kernel_symbols(raw)
        _, base = next(symbols)
        sym = dict(symbols)
        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(base, 16 << 20)
        cpu.mem_write(base, raw)
        mmc, host, board, regs, done = range(0x10000, 0x15000, 4096)
        cpu.mem_map(mmc, 0x8000)
        cpu.reg_write(SP, 0x17ff0)

        def put(p, v):
            cpu.mem_write(p, struct.pack("<I", v))

        def word(p):
            return struct.unpack("<I", cpu.mem_read(p, 4))[0]

        put(mmc + 0x184, sym[b"dw_mci_ops"])
        self.assertEqual(word(sym[b"dw_mci_ops"] + 0x14), sym[b"dw_mci_set_ios"])
        put(mmc + 0x190, 400000)
        put(mmc + 0x3c4, host)
        put(mmc + 0x3f4, 1)  # card present
        put(host + 8, regs)
        put(host + 0x114, board)
        put(host + 0x134, mmc)
        events = []

        def observe(vm, access, addr, size, value, _):
            self.assertEqual(size, 4)
            self.assertIn(addr - regs, (4, 0x74))
            if addr == regs + 4:
                events.append(("power", value))

        def call(vm, addr, size, name):
            a, b = vm.reg_read(R0), vm.reg_read(R1)
            if name == b"dw_mci_set_ios":
                self.assertEqual((a, b), (mmc, mmc + 0x1ec))
                events.append(("ios", vm.mem_read(b + 8, 1)[0], word(b)))
                return
            if name == b"_set_bit":
                self.assertEqual((a, b), (1, mmc + 0x3f4))
                put(b, word(b) | (1 << a))
            elif name == b"__mmc_set_signal_voltage":
                self.assertEqual(a, mmc)
                events.append(("signal", b))
            elif name == b"msleep":
                events.append(("sleep", a))
            vm.reg_write(R0, 250 if name == b"msecs_to_jiffies" else 0)
            vm.reg_write(PC, vm.reg_read(LR))

        cpu.hook_add(UC_HOOK_MEM_WRITE, observe, begin=regs, end=regs + 4095)
        for name in b"""dw_mci_set_ios mmc_retune_disable msecs_to_jiffies dw_mci_setup_bus
                       _set_bit __mmc_set_signal_voltage msleep _cond_resched __loop_const_udelay""".split():
            cpu.hook_add(UC_HOOK_CODE, call, name, begin=sym[name], end=sym[name])

        def switch(action):
            cpu.reg_write(R0, mmc)
            cpu.reg_write(R1, 1 << 20)
            cpu.reg_write(LR, done)
            cpu.emu_start(sym[action], done, count=1024)
            self.assertEqual(cpu.reg_read(PC), done)

        for initial in (0, 0xa0):
            with self.subTest(initial=initial):
                put(regs + 4, initial)
                events.clear()
                switch(b"mmc_power_up")
                self.assertEqual(events, [("ios", 1, 0), ("power", initial | 1), ("signal", 0),
                                          ("sleep", 10), ("ios", 2, 400000), ("sleep", 10)])
                self.assertEqual(word(regs + 4), initial | 1)
                events.clear()
                switch(b"mmc_power_up")
                self.assertEqual(events, [])
                switch(b"mmc_power_off")
                self.assertEqual(events, [("ios", 0, 0), ("power", initial)])
                self.assertEqual(word(regs + 4), initial)
                events.clear()
                switch(b"mmc_power_off")
                self.assertEqual(events, [])
