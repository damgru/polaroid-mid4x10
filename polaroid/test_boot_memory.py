"""Model the ARM self-relocator separately from the external DTB."""
import os
import subprocess
import sys
from pathlib import Path
import unittest

from check_boot_memory import INITRD, RAM, RESOURCE_DTB, TAGS, check_build, collisions, spans


def fixture(size=5780352):
    symbols = dict(restart=0xdc, wont_overwrite=0x1b4, reloc_code_end=0x930, _edata=0x277ed8)
    return spans(size, 0x392a4, symbols, 0x278ef0)


class BootMemoryTest(unittest.TestCase):
    def test_bounds_cli_rejects_partial_handoff(self):
        checker = Path(__file__).with_name("check_boot_memory.py")
        for args in ([], ["--bounds-only", "tree.dtb"], ["--bounds-only", "--image", "slot"],
                     ["--bounds-only", "--r2", "0"]):
            result = subprocess.run([sys.executable, "-B", checker, "unused", *args], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"--bounds-only", result.stderr.splitlines()[-1])

    def test_self_relocation_does_not_move_external_dtb(self):
        regions = fixture()
        self.assertEqual(regions["relocated decompressor"], (0x6058bc00, 0x60804a30))
        self.assertEqual(regions["decompression heap"], (0x60804a30, 0x60814a30))
        self.assertEqual(collisions(regions, TAGS, 4096), ["Image"])
        self.assertEqual(collisions(regions, RESOURCE_DTB, 4096), [])
        self.assertEqual(collisions(fixture(18970576), RESOURCE_DTB, 4096), ["Image"])

    def test_range_edges_and_alignment(self):
        regions = fixture()
        self.assertEqual(collisions(regions, RAM, 16384), [])
        self.assertEqual(collisions(regions, RAM, 16385), ["page tables"])
        self.assertIn("BSS", collisions(regions, 0x6058b380, 8))
        self.assertEqual(collisions(regions, 0x60814a28, 8), ["decompression heap"])
        self.assertEqual(collisions(regions, 0x60814a30, 8), [])
        for address, length in [(TAGS + 4, 8), (RAM - 8, 8), (RAM, 0), (RAM, 0x20000001)]:
            with self.assertRaises(ValueError):
                collisions(regions, address, length)

    def test_small_image_and_no_relocation(self):
        regions = fixture(0x100000)
        self.assertNotIn("relocated decompressor", regions)
        self.assertEqual(regions["decompression heap"], (0x60680ef0, 0x60690ef0))

    def test_relocation_can_hit_ramdisk_even_when_image_fits(self):
        with self.assertRaisesRegex(ValueError, r"decompression heap ends at 0x[0-9a-f]+, [1-9]\d* bytes .*initramfs"):
            fixture(INITRD - RAM - 0x100000)

    @unittest.skipUnless(os.getenv("BOOT_MEMORY_BUILD"), "set BOOT_MEMORY_BUILD to a Linux 7.3.9 build")
    def test_private_zimage(self):
        _, regions = check_build(Path(os.environ["BOOT_MEMORY_BUILD"]))
        self.assertIn("Image", collisions(regions, TAGS, 8))
        self.assertIn("relocated decompressor", regions)
