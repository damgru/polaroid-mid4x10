"""Observe the matched factory GSL IRQ and PM callbacks before input-core filtering."""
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

    def test_irq_coordinates(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_R2 as R2, UC_ARM_REG_R3 as R3,
                                       UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR, UC_ARM_REG_PC as PC)

        raw = decompress(matched_kernel(*(Path(os.environ[k]) for k in FILES)))
        symbols = list(kernel_symbols(raw))
        base, sym = symbols[0][1], dict(symbols)
        vm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        vm.mem_map(base, 16 << 20)
        vm.mem_write(base, raw)
        state, client, input_dev, buf, done = range(0x10000, 0x15000, 4096)
        vm.mem_map(state, 0x10000)
        vm.mem_write(state, struct.pack("<II", client, input_dev))
        vm.mem_write(state + 40, struct.pack("<I", 321))
        vm.mem_write(sym[b"gsl_client"], struct.pack("<I", client))
        events, trace = [], []

        def intercept(cpu, pc, size, name):
            a, b, c, d = (cpu.reg_read(reg) for reg in (R0, R1, R2, R3))
            result = 0
            if name == b"__kmalloc":
                self.assertEqual(a, 24)
                cpu.emu_stop()
                return
            if name == b"queue_work_on":
                self.assertEqual(c, state + 8)
                trace.append("queue")
                result = 1
            elif name == b"gsl_ts_read":
                self.assertEqual((a, b, c, d), (client, 0x80, buf, len(frame)))
                trace.append("read")
                cpu.mem_write(c, frame)
                result = d
            elif name == b"input_event":
                self.assertEqual(a, input_dev)
                events.append((b, c, d))
            elif name == b"input_mt_report_slot_state":
                self.assertEqual((a, b, c), (input_dev, 0, 0))
            elif name in (b"disable_irq_nosync", b"enable_irq"):
                self.assertEqual(a, 321)
                trace.append(name)
            elif name != b"printk":
                self.fail("unexpected controller write")
            cpu.reg_write(R0, result)
            cpu.reg_write(PC, cpu.reg_read(LR))

        for name in b"""printk __kmalloc disable_irq_nosync queue_work_on gsl_ts_read
                        gsl_ts_write input_event input_mt_report_slot_state enable_irq""".split():
            vm.hook_add(UC_HOOK_CODE, intercept, name, begin=sym[name], end=sym[name])

        def call(name, arg, stop=done):
            vm.reg_write(SP, state + 0x10000)
            vm.reg_write(LR, done)
            vm.reg_write(R0, arg)
            vm.reg_write(R1, state)
            vm.emu_start(sym[name], done, count=1000000)
            self.assertEqual(vm.reg_read(PC), stop)

        # Let the pinned kernel choose its descriptor and calculate the frame size.
        call(b"gslX680_ts_init", client, sym[b"__kmalloc"])
        vm.mem_write(state + 32, struct.pack("<I", buf))

        def sample(points):
            nonlocal frame
            frame = (struct.pack("<I", len(points)) + b"".join(
                struct.pack("<HH", y, x) for x, y in points)).ljust(24, b"\0")
            trace.clear()
            events.clear()
            call(b"gsl_ts_irq", 321)
            call(b"gslX680_ts_worker", state + 8)
            self.assertEqual(trace, [b"disable_irq_nosync", "queue", "read", b"enable_irq"])
            self.assertEqual(events[-1], (0, 0, 0))

        frame = b""
        def replay(points):
            call(b"gsl_DataInit", sym[b"gsl_config_data_id"])
            for _ in range(5):
                sample(points)
            axes = [(code, value) for kind, code, value in events
                    if kind == 3 and code in (47, 53, 54)]
            for _ in range(5):
                sample([])
            self.assertEqual([v for t, c, v in events if (t, c) == (3, 57)],
                             [0xffffffff] * 10)
            return axes

        for points, expected in [
            ([(400, 240)], [(611, 354)]),
            ([(32, 448)], [(791, 240)]),
            ([(1632, 448)], [(10, 240)]),
            ([(832, 32)], [(400, 467)]),
            ([(832, 864)], [(400, 15)]),
            ([(832, 448), (512, 256)], [(400, 240), (557, 345)]),
        ]:
            with self.subTest(points=points):
                axes = replay(points)
                self.assertEqual(axes, [pair for slot, (x, y) in enumerate(expected, 1)
                                        for pair in ((47, slot), (53, x), (54, y))])

        # Compare a candidate inverted linear mapping at cell centres.
        errors = []
        for x in range(32, 1664, 64):
            for y in range(32, 896, 64):
                axes = replay([(x, y)])
                self.assertEqual([code for code, _ in axes], [47, 53, 54])
                errors.append((abs(axes[1][1] - round(800 * (1664 - x) / 1664)),
                               abs(axes[2][1] - round(480 * (896 - y) / 896))))
        self.assertEqual(tuple(map(max, zip(*errors))), (6, 4))
