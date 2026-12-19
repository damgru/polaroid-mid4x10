"""External FDT handoff and overwritten memory detection."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from qemu_external import ENTRY, INITRD, R2, external
from qemu_handoff import IMAGE, run


@unittest.skipUnless(os.getenv("EXTERNAL_QEMU_BUILD"), "requires SMP SD build and QEMU")
class ExternalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(os.environ["EXTERNAL_QEMU_BUILD"])

    def test_both_r2_values(self):
        with patch("qemu_external.run", wraps=run) as execute, redirect_stdout(io.StringIO()):
            external(self.build)
        self.assertEqual([call.args[2] for call in execute.call_args_list], list(R2))
        for call in execute.call_args_list:
            self.assertEqual(call.args[0], ENTRY)
            base, pattern = call.kwargs["external_ramdisk"]
            self.assertEqual((base, len(pattern)), (INITRD, 1414144))

    def test_actual_decompression_overwrites_misplaced_inputs(self):
        boot = self.build / "arch/arm/boot"
        image = (boot / "Image").read_bytes()
        z = (boot / "zImage").read_bytes()
        tree = (self.build / "rk3126-midb147pce51-sd.dtb").read_bytes()
        # Verify the full Image, then detect the overwritten external input.
        bad = IMAGE + 0x100000
        for r2, base in ((bad, INITRD), (R2[0], bad)):
            with self.subTest(r2=r2), self.assertRaisesRegex(ValueError, f"memory differs at block {bad:#x}"):
                run(ENTRY, z, r2, image, tree, external_ramdisk=(base, b"canary" * 512))
