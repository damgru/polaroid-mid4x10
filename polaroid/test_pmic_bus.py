"""AXP192 MFD transaction checks. Only the optional live test invokes QEMU."""
import os
from pathlib import Path
import unittest

from ram.pmic_smoke import run, verify


POLL = b"""AXP20x variant AXP192 found
AXP20X driver loaded
4127200
434000
MID4X10 PMIC ADC disabled ENODATA
MID4X10 PMIC poweroff
reboot: Power down
MID4X10 PMIC write 32=93
"""


class PmicBusTest(unittest.TestCase):
    def test_transaction_scope(self):
        verify(POLL, False)
        with self.assertRaisesRegex(ValueError, "write"):
            verify(POLL, True)
        for bad in (POLL.replace(b"ENODATA", b"4127200"),
                    POLL.replace(b"32=93", b"32=80"),
                    POLL.replace(b"434000", b"434000\nMID4X10 PMIC write 82=c0"),
                    POLL.replace(b"4127200", b"4127200\nMID4X10 PMIC invalid transfer"),
                    POLL.replace(b"reboot: Power down\n", b"") + b"reboot: Power down\n"):
            with self.assertRaises(ValueError):
                verify(bad, False)

    @unittest.skipUnless(os.getenv("PMIC_TEST_KERNEL") and os.getenv("PMIC_TEST_MODULES"),
                         "needs ARM kernel, AXP192 test modules and QEMU")
    def test_arm_mfd(self):
        run(Path(os.environ["PMIC_TEST_KERNEL"]), Path(os.environ["PMIC_TEST_MODULES"]))
