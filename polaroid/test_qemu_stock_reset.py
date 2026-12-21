"""Nonsecure reset trace checks and optional private guest."""
import os
import re
from importlib.util import find_spec
from pathlib import Path
import unittest

from qemu_mini_irq import ENTRY, check_console, check_resume, run as run_irq
from qemu_stock_reset import BASE, RESET_PATH, run, run_mini, verify_mini, verify_reset


class ResetTest(unittest.TestCase):
    def test_mini_trace(self):
        secure = "I/TC: Primary CPU switching to normal world boot\n"
        trace = ""
        for pc in (0, *range(0x20c, 0x28c, 4)):
            mode = "92 -ZC- A NS irq32" if 0x26c <= pc <= 0x278 else "93 -ZC- A NS svc32"
            trace += f"R15={BASE + pc:08x}\nPSR=600000{mode}\n"
        verify_mini(trace, secure)
        for bad in (trace.replace(" NS ", " S ", 1), trace.replace("0093", "00d3", 1),
                    trace.replace("irq32", "svc32", 1), trace.replace("60000278", "60000274"),
                    trace + trace, trace[:-6]):
            with self.assertRaises(ValueError):
                verify_mini(bad, secure)
        for bad in ("", secure * 2, secure + "Panic"):
            with self.assertRaisesRegex(ValueError, "OP-TEE return"):
                verify_mini(trace, bad)

    @unittest.skipUnless(all(os.getenv(k) for k in ("RKRAM_WORK", "MINI_QEMU", "RKBIN_INPUTS")),
                         "needs single-core monitor, patched QEMU and pinned RK3126 MiniLoader")
    def test_mini_entry(self):
        run_mini(*(Path(os.environ[k]) for k in ("RKRAM_WORK", "MINI_QEMU", "RKBIN_INPUTS")))

    @unittest.skipUnless(all(os.getenv(k) for k in ("RKRAM_WORK", "MINI_QEMU", "RKBIN_INPUTS")),
                         "needs single-core monitor, patched QEMU and pinned RK3126 MiniLoader")
    def test_irq_entry(self):
        run_irq(*(Path(os.environ[k]) for k in ("RKRAM_WORK", "MINI_QEMU", "RKBIN_INPUTS")))

    def test_irq_resume(self):
        before = (*range(15), ENTRY, 0x600000b3)
        after = (*range(5), 0x63000000, *range(6, 15), ENTRY + 2, before[16])
        check_resume(before, after, after[5])
        for i in range(17):
            bad = list(after)
            bad[i] ^= 1
            with self.assertRaises(ValueError):
                check_resume(before, tuple(bad), after[5])
        with self.assertRaises(ValueError):
            check_resume((*before[:16], 0xf3), (*after[:16], 0xf3), after[5])

    def test_irq_console(self):
        report = "E/TC: Mask unhandled interrupt (null):33\n"
        check_console(report, True)
        check_console("", False)
        for bad in ("", report * 2, report.replace(":33", ":34"), report + "E/TC: unrelated"):
            with self.assertRaises(ValueError):
                check_console(bad, True)
        with self.assertRaises(ValueError):
            check_console(report, False)

    def test_reset_trace(self):
        secure = "I/TC: Primary CPU switching to normal world boot\n"
        trace = "".join(f"R15={BASE + offset:08x}\nPSR=60000093 -ZC- A NS svc32\n"
                        for offset in RESET_PATH)
        verify_reset(trace, secure)
        for bad in (trace.replace(" NS ", " S ", 1), trace.replace("0093", "00d3", 1),
                    trace.replace("60000528", "6000052c"), trace + trace, trace[:-6],
                    trace.replace("60000778", "60000f08")):
            with self.assertRaises(ValueError):
                verify_reset(bad, secure)
        for bad in ("", secure * 2, secure + "Panic"):
            with self.assertRaisesRegex(ValueError, "OP-TEE return"):
                verify_reset(trace, bad)

    @unittest.skipUnless(os.getenv("RKRAM_WORK") and os.getenv("SD_SELECTOR"),
                         "needs one-core RK RAM monitor and private U-Boot")
    def test_stock_reset(self):
        run(Path(os.environ["RKRAM_WORK"]), Path(os.environ["SD_SELECTOR"]))

    def test_pll_settings(self):
        from stock_clocks import expected_io
        operations = expected_io()
        self.assertEqual(len(operations), 31)
        writes = {offset: value for offset, value in operations if value is not None}
        self.assertFalse(any(0x10 <= offset < 0x20 for offset in writes))
        for offset, mhz in ((0, 300), (0x20, 400), (0x30, 594)):
            con0, con1 = writes[offset], writes[offset + 4]
            self.assertEqual(24 * (con0 & 0xfff), mhz * (con1 & 63) * ((con0 >> 12) & 7) * ((con1 >> 6) & 7))
            self.assertEqual(writes[offset + 8], 0)
            self.assertEqual(operations.count((offset + 4, None)), 2)

    def test_pwm_clock_handoff(self):
        from stock_clocks import expected_io

        patch = Path(__file__).with_name("qemu-10.2.1-gic.patch").read_text()
        regs = {int(off, 16): int(value, 16) for off, value in
                re.findall(r"^\+ +clk\[(0x\w+) / 4\] = (0x\w+);$", patch, re.M)}
        self.assertIn("clk[0x40 / 4] = BIT(12);", patch)
        writes = {off: val for off, val in expected_io() if val is not None}
        # PLL status bit 10 is set by the model after lock.
        for off in (0, 0x20, 0x30, 0x6c):
            self.assertEqual(regs[off], writes[off] & 0xffff)
            if off != 0x6c:
                self.assertEqual(regs[off + 4], (writes[off + 4] & 0xffff) | 0x400)
        for off in range(0, 64, 16):
            con0, con1 = regs[off], regs[off + 4]
            self.assertTrue((con0 >> 12) & 7 and con1 & 63 and (con1 >> 6) & 7)
        select = regs[0x6c]
        self.assertEqual(select >> 14, 0)
        pclk = 594000000 // ((select & 31) + 1) >> ((select >> 12) & 3)
        self.assertEqual(pclk, 74250000)
        self.assertEqual(pclk * 25000 // 10**9, 1856)

    @unittest.skipUnless(os.getenv("RKRAM_WORK") and os.getenv("SD_SELECTOR") and find_spec("unicorn"),
                         "needs virtual monitor, private U-Boot and Unicorn")
    def test_stock_clocks(self):
        run(Path(os.environ["RKRAM_WORK"]), Path(os.environ["SD_SELECTOR"]), clocks=True)

    def test_bad_relocations(self):
        import struct
        from stock_relocation import COPY, expected_image
        with self.assertRaisesRegex(ValueError, "truncated"):
            expected_image(bytes(COPY))
        for address, kind in ((BASE - 4, 23), (BASE + COPY, 23), (BASE + 1, 23), (BASE, 0)):
            with self.subTest(address=address, kind=kind), self.assertRaisesRegex(ValueError, "relative"):
                expected_image(bytes(COPY) + struct.pack("<II", address, kind) * 2987)

    @unittest.skipUnless(os.getenv("RKRAM_WORK") and os.getenv("SD_SELECTOR") and find_spec("unicorn"),
                         "needs virtual monitor, private U-Boot and Unicorn")
    def test_stock_relocation(self):
        from unittest.mock import patch
        from stock_relocation import exercise
        work, loader = Path(os.environ["RKRAM_WORK"]), Path(os.environ["SD_SELECTOR"])
        run(work, loader, relocate=True)
        with patch("stock_relocation.exercise", lambda cpu, payload, rom: exercise(cpu, payload, 0)):
            with self.assertRaisesRegex(ValueError, "global data at 0x88"):
                run(work, loader, relocate=True)
