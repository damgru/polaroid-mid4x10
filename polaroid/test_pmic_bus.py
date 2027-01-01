"""AXP192 MFD transaction checks. Only the optional live test invokes QEMU."""
import os
from pathlib import Path
import unittest

from ram.pmic_smoke import run, verify, verify_snapshot


POLL = b"""AXP20x variant AXP192 found
AXP20X driver loaded
MID4X10 PMIC mode 00
AXP192 radio outputs unavailable
4127200
434000
MID4X10 PMIC ADC disabled ENODATA
MID4X10 PMIC poweroff
reboot: Power down
MID4X10 PMIC write 32=93
"""


class PmicBusTest(unittest.TestCase):
    def test_snapshot_scope(self):
        log = b"""MID4X10 snapshot read 95 len 1
MID4X10 snapshot read 96 len 1
AXP192 snapshot REG95=85 REG96=0d
MIDB147PCE51: AXP192 REG95=85 REG96=0d
MIDB147PCE51: AXP192 REG95=85 REG96=0d
MID4X10 snapshot poweroff
reboot: Power down
"""
        verify_snapshot(log, True, False)
        for bad in (log.replace(b"96 len 1", b"96 len 2"),
                    log.replace(b"REG95=85", b"REG95=00"),
                    b"MID4X10 PMIC write 40=01\n" + log,
                    b"AXP20X driver loaded\n" + log):
            with self.assertRaises(ValueError):
                verify_snapshot(bad, True, False)
        failed = log.replace(b"AXP192 snapshot REG95=85 REG96=0d", b"AXP192 state read failed")
        failed = failed.replace(b"REG95=85 REG96=0d", b"unavailable")
        verify_snapshot(failed, True, True)
        with self.assertRaises(ValueError):
            verify_snapshot(failed + b"AXP192 snapshot REG95=85 REG96=00\n", True, True)

    def test_failed_probe_preempts_report_newline(self):
        report = b"MIDB147PCE51: AXP192 unavailable"
        block = b"""[    0.710001] MID4X10 snapshot read 95 len 1
[    0.710002] MID4X10 PMIC mode 85
[    0.710003] MID4X10 snapshot read 96 len 1
[    0.710004] mid4x10-snapshot 0-0034: error -121: AXP192 state read failed
[    0.710005] mid4x10-snapshot 0-0034: probe with driver mid4x10-snapshot failed with error -121
"""
        log = report + block + b"\n" + report + b"\nMID4X10 snapshot poweroff\nreboot: Power down\n"
        verify_snapshot(log, True, True)
        for bad in (log.replace(b"\n\n", b"\n"), log.replace(b"mode 85", b"mode 00"),
                    log.replace(b"0.710001", b"no-time"), log.replace(b"unavailable", b"unavailable!", 1),
                    log.replace(block, b"ignored" + block), log.replace(report, b"", 1),
                    log + report + b"\n", log + b"MID4X10 PMIC write 96=0e\n"):
            with self.assertRaises(ValueError):
                verify_snapshot(bad, True, True)

    def test_transaction_scope(self):
        verify(POLL, False, False)
        with self.assertRaisesRegex(ValueError, "write"):
            verify(POLL, True, False)
        for bad in (POLL.replace(b"ENODATA", b"4127200"),
                    POLL.replace(b"32=93", b"32=80"),
                    POLL.replace(b"434000", b"434000\nMID4X10 PMIC write 82=c0"),
                    POLL.replace(b"4127200", b"4127200\nMID4X10 PMIC invalid transfer"),
                    POLL.replace(b"reboot: Power down\n", b"") + b"reboot: Power down\n"):
            with self.assertRaises(ValueError):
                verify(bad, False, False)

    def test_camera_latches(self):
        for camera, value in (("front", b"75"), ("rear", b"73")):
            write = b"MID4X10 PMIC write 94=" + value
            log = POLL.replace(b"4127200", write + b"\n4127200")
            verify(log, False, False, camera=camera)
            for bad in (POLL, log.replace(write, write + b"\n" + write),
                        log.replace(write, b"MID4X10 PMIC write 94=71"),
                        log.replace(write, b"MID4X10 PMIC write 96=75")):
                with self.assertRaises(ValueError):
                    verify(bad, False, False, camera=camera)
            with self.assertRaises(ValueError):
                verify(log, False, False, camera="input")
        blocked = POLL.replace(b"4127200", b"AXP192 camera lines unavailable\n4127200")
        verify(blocked, False, False, camera="input")
        with self.assertRaises(ValueError):
            verify(POLL, False, False, camera="input")

    def test_radio_latch(self):
        ready = POLL.replace(b"mode 00\nAXP192 radio outputs unavailable",
                             b"mode 85\nMID4X10 PMIC mode 85\nMID4X10 PMIC write 96=0c\n"
                             b"MID4X10 PMIC mode 85\nMID4X10 PMIC write 96=0e")
        verify(ready, False, True)
        for bad in (ready.replace(b"96=0e", b"96=0f"),
                    ready.replace(b"mode 85", b"mode 00", 1),
                    ready.replace(b"96=0c", b"95=85"),
                    ready.replace(b"MID4X10 PMIC mode 85\n", b"", 1)):
            with self.assertRaises(ValueError):
                verify(bad, False, True)
        with self.assertRaises(ValueError):
            verify(POLL.replace(b"AXP192 radio outputs unavailable", b""), False, False)

    @unittest.skipUnless(os.getenv("PMIC_TEST_KERNEL") and os.getenv("PMIC_TEST_MODULES"),
                         "needs ARM kernel, AXP192 test modules and QEMU")
    def test_arm_mfd(self):
        run(Path(os.environ["PMIC_TEST_KERNEL"]), Path(os.environ["PMIC_TEST_MODULES"]))
