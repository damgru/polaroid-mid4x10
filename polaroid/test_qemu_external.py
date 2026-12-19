"""External FDT handoff and overwritten memory detection."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from qemu_external import ENTRY, INITRD, LAYOUTS, external, modeled_layout
from qemu_handoff import IMAGE, run


class LayoutTest(unittest.TestCase):
    def test_alignment_and_stack_guard(self):
        self.assertEqual(modeled_layout(), (0x65600000, INITRD))
        self.assertEqual(modeled_layout(0x65626800), (0x65600000, INITRD))
        self.assertEqual(modeled_layout(0x656267F8), (0x65400000, INITRD))
        self.assertEqual(modeled_layout(move=True), (0x65400000, 0x655CE000))
        self.assertEqual(modeled_layout(move=True, ramdisk_size=2864840), (0x65400000, 0x6546C000))
        self.assertEqual(modeled_layout(move=True, ramdisk_size=5596 * 512), (0x65400000, 0x6546B000))
        with self.assertRaises(ValueError):
            modeled_layout(0x63811000)


@unittest.skipUnless(os.getenv("EXTERNAL_QEMU_BUILD"), "requires SMP SD build and QEMU")
class ExternalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(os.environ["EXTERNAL_QEMU_BUILD"])

    def test_modeled_and_boundary_r2_values(self):
        with patch("qemu_external.run", wraps=run) as execute, redirect_stdout(io.StringIO()):
            external(self.build)
        self.assertEqual([(call.args[2], call.kwargs["external_ramdisk"][0])
                          for call in execute.call_args_list], list(LAYOUTS))
        for call in execute.call_args_list:
            self.assertEqual(call.args[0], ENTRY)
            _, pattern = call.kwargs["external_ramdisk"]
            self.assertEqual(len(pattern), 1414144)

    def test_actual_decompression_overwrites_misplaced_inputs(self):
        boot = self.build / "arch/arm/boot"
        image = (boot / "Image").read_bytes()
        z = (boot / "zImage").read_bytes()
        tree = (self.build / "rk3126-midb147pce51-sd.dtb").read_bytes()
        # Verify the full Image, then detect the overwritten external input.
        bad = IMAGE + 0x100000
        for r2, base in ((bad, INITRD), (LAYOUTS[0][0], bad)):
            with self.subTest(r2=r2), self.assertRaisesRegex(ValueError, f"memory differs at block {bad:#x}"):
                run(ENTRY, z, r2, image, tree, external_ramdisk=(base, b"canary" * 512))
