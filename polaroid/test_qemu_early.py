"""Optional diskless early boot experiment for the physical kernel profile."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import unittest

from qemu_early import early


@unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires ARM hardware build and QEMU")
class EarlyBootTest(unittest.TestCase):
    def test_in_place_relocated_and_stale(self):
        with redirect_stdout(io.StringIO()) as output:
            early(Path(os.environ["EARLY_QEMU_BUILD"]))
        self.assertEqual([line for line in output.getvalue().splitlines() if line.startswith("FDT")], [
            "FDT initrd=0x65bf0000, reserved=0x65bf0000+1261568, XBC nodes=5, bytes=103",
            "FDT initrd=0x655f3000, reserved=0x655f3000+1261568, XBC nodes=5, bytes=103",
            "FDT initrd=0x65bf0000, reserved=0x62000000+8388608, XBC nodes=0, bytes=0",
        ])
