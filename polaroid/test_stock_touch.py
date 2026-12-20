"""Observe the matched factory GSL PM callbacks before input-core filtering."""
import os
from pathlib import Path
import struct
import subprocess
import unittest

from stock_kernel import decompress, kernel_symbols, matched_kernel


FILES = ("STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY")


@unittest.skipUnless(all(os.getenv(k) for k in FILES), "needs private matched images and Unicorn")
class StockTouchTest(unittest.TestCase):
    def test_suspend_and_resume(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_R3 as R3,
                                       UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC)

        dtb, boot, recovery = (Path(os.environ[k]) for k in FILES)
        props = subprocess.check_output(["fdtget", "-p", dtb, "/i2c@2005a000/ts@40"]).split()
        self.assertNotIn(b"wake-gpio", props)
        raw = decompress(matched_kernel(dtb, boot, recovery))
        symbols = list(kernel_symbols(raw))
        base, sym = symbols[0][1], dict(symbols)
        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.mem_map(base, 16 << 20)
        vm.mem_write(base, raw)
        state, client, input_dev, done = range(0x10000, 0x14000, 4096)
        vm.mem_map(state, 0x8000)
        vm.mem_write(state, struct.pack("<II", client, input_dev))
        vm.mem_write(state + 0x28, struct.pack("<I", 321))
        # Pinned driver's global wake pin stays unset for this simulated board.
        data, = struct.unpack_from("<I", raw, sym[b"gsl_ts_resume"] - base + 0xcc)
        self.assertEqual(bytes(vm.mem_read(data + 0x5c, 4)), bytes(4))
        hooks = {sym[name]: name for name in b"""dev_get_drvdata input_event input_mt_report_slot_state
                 disable_irq_nosync enable_irq msleep printk gsl_DataInit gsl_ts_write gsl_ts_read
                 gpio_direction_output __gpio_set_value""".split()}
        events = []

        def intercept(cpu, pc, size, context):
            if pc not in hooks:
                return
            name = hooks[pc]
            a, b, c, d = (cpu.reg_read(reg) for reg in (R0, R1, R2, R3))
            result = 0
            if name == b"dev_get_drvdata":
                result = state
            elif name == b"input_event":
                self.assertEqual(a, input_dev)
                events.append((b, c, d))
            elif name == b"input_mt_report_slot_state":
                self.assertEqual((a, b, c), (input_dev, 0, 0))
                events.append("inactive")
            elif name in (b"disable_irq_nosync", b"enable_irq"):
                self.assertEqual(a, 321)
                events.append(name)
            elif name == b"gsl_ts_write":
                self.assertEqual(a, client)
                self.assertIn(d, (1, 4))
                events.append((b, bytes(cpu.mem_read(c, d))))
            elif name == b"gsl_ts_read":
                self.assertEqual((a, b, d), (client, 0xb0, 4))
                cpu.mem_write(c, b"\x5a" * 4)
                events.append("ready")
                result = 4
            elif name not in (b"printk", b"msleep", b"gsl_DataInit"):
                self.fail("unexpected GPIO access")
            cpu.reg_write(R0, result)
            cpu.reg_write(PC, cpu.reg_read(LR))

        vm.hook_add(UC_HOOK_CODE, intercept)
        releases = []
        for slot in range(1, 11):
            releases.extend([(3, 47, slot), (3, 57, 0xffffffff), "inactive"])
        releases.append((0, 0, 0))
        for callback in (b"gsl_ts_suspend", b"gsl_ts_resume"):
            events.clear()
            vm.reg_write(SP, state + 0x8000)
            vm.reg_write(LR, done)
            vm.reg_write(R0, client)
            vm.emu_start(sym[callback], done, count=2000)
            self.assertEqual((vm.reg_read(PC), vm.reg_read(R0)), (done, 0))
            if callback == b"gsl_ts_suspend":
                # The vendor code also reports a synthetic contact after the releases.
                self.assertEqual(events, [b"disable_irq_nosync", *releases, (3, 47, 1),
                                          (3, 57, 1), (3, 48, 10), (3, 53, 1), (3, 54, 1),
                                          (3, 50, 1), (0, 0, 0)])
            else:
                self.assertEqual(events, [(0xe0, b"\x88"), (0xe4, b"\x04"), (0xbc, bytes(4)),
                                          (0xe0, b"\0"), "ready", *releases, b"enable_irq"])
