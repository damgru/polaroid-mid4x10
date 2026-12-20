"""Nonsecure reset trace checks and optional private guest."""
import os
from pathlib import Path
import unittest

from qemu_stock_reset import BASE, RESET_PATH, run, verify_reset


class ResetTest(unittest.TestCase):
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
