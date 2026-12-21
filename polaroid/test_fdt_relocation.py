"""Private loader tests use only the pinned code and locally supplied trees."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import struct
import tempfile
import unittest

from check_radio import cells

from check_fdt_relocation import relocate
from check_sd_selector import load
from qemu_early import early
from qemu_external import INITRD


class RelocationTest(unittest.TestCase):
    def test_requires_explicit_fixups(self):
        with self.assertRaisesRegex(ValueError, "rockchip-fixups"):
            early(Path("unused"), loader_fdt=Path("unused"))

    def test_trust_gap_requires_firmware_banks(self):
        with self.assertRaisesRegex(ValueError, "trust gap requires"):
            early(Path("unused"), trust_gap=True)

    def test_guarded_entry_requires_shared_monitor(self):
        for options in ({}, {"loader_fdt": Path("unused"), "qemu_sd_guard": True}):
            with self.assertRaisesRegex(ValueError, "guarded entry needs"):
                early(Path("unused"), loader_entry=True, **options)

    def test_guarded_relocated_entry_still_requires_shared_monitor(self):
        with self.assertRaisesRegex(ValueError, "guarded entry needs"):
            early(Path("unused"), relocated_entry=True, loader_fdt=Path("unused"),
                  qemu_monitor=("work", "aosp", "hal"), qemu_sd_guard=True)

    def test_relocated_entry_needs_single_monitor(self):
        for options in ({}, {"qemu_monitor": ("work", "aosp", "hal"), "qemu_dual": True},
                        {"qemu_monitor": ("work", "aosp", "hal"), "qemu_quad": True}):
            with self.assertRaisesRegex(ValueError, "single-core virtual monitor"):
                early(Path("unused"), relocated_entry=True, **options)

    def test_entry_still_requires_monitor_slot(self):
        with self.assertRaisesRegex(ValueError, "Android stock slot"):
            early(Path("unused"), loader_entry=True, loader_fdt=Path("unused"),
                  qemu_monitor=("work", "aosp", "hal"))

    def test_unrecognized_code(self):
        with self.assertRaisesRegex(ValueError, "unsupported loader"):
            relocate(bytes(4096), bytes(64))


@unittest.skipUnless(os.getenv("SD_SELECTOR") and os.getenv("STOCK_DTB"),
                     "requires private U-Boot, stock tree and Unicorn")
class StockTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = load(Path(os.environ["SD_SELECTOR"]))
        cls.tree = Path(os.environ["STOCK_DTB"]).read_bytes()

    def test_handoff_timeout_rejects_even_complete_path(self):
        from unittest.mock import patch
        from unicorn import Uc, UC_QUERY_TIMEOUT
        jumps = []
        with patch.object(Uc, "query", return_value=1) as query:
            with self.assertRaisesRegex(ValueError, "host timeout during bootrk"):
                relocate(self.code, self.tree, prepare=lambda _: self.tree, on_entry=jumps.append)
        query.assert_called_once_with(UC_QUERY_TIMEOUT)
        self.assertEqual(jumps, [])

    def test_nominal_and_lower_stack(self):
        self.assertEqual(len(self.tree), 79866)
        for sp, expected in ((0x65626800, 0x65600000), (0x656267f8, 0x65400000)):
            address, rd, tree = relocate(self.code, self.tree, stack=sp)
            self.assertEqual((address, rd), (expected, INITRD))
            self.assertEqual(tree, self.tree[:4] + struct.pack(">I", 92154) +
                             self.tree[8:] + bytes(12288))

    def test_moved_boot_and_recovery(self):
        for sectors, expected in ((2762, 0x655ce000), (5596, 0x6546b000)):
            address, rd, _ = relocate(self.code, self.tree, move=True, ramdisk_size=sectors * 512)
            self.assertEqual((address, rd), (0x65400000, expected))

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires board SD tree")
    def test_actual_memory_and_initrd_fixups(self):
        tree = (Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb").read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "guest.dtb"
            for move, mib in ((False, 512), (True, 1024)):
                jumps = []
                start, rd, result = relocate(self.code, tree, move=move, prepare=lambda _: tree,
                                             memory_mib=mib, on_entry=jumps.append)
                self.assertEqual(jumps, [(0, 3066, start, 0x60005b34, 0x62000000)])
                path.write_bytes(result)
                self.assertEqual(cells(path, "/memory@60000000", "reg"), (0x60000000, mib << 20))
                self.assertEqual(cells(path, "/chosen", "linux,initrd-start"), (rd,))
                self.assertEqual(cells(path, "/chosen", "linux,initrd-end"), (rd + 1414144,))
                self.assertEqual(struct.unpack_from(">4Q", result, 40), (start, len(result) - 128, rd, 1414144))
            with self.assertRaisesRegex(ValueError, "packed guest tree"):
                relocate(self.code, tree, prepare=lambda _: result)

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires board tree")
    def test_earlier_ddr_banks_survive_loader_setup(self):
        tree = (Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb").read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "banks.dtb"
            for mib, start, size in ((512, 0x68800000, 0x400000), (1024, 0x68400000, 0x1000000)):
                with self.subTest(mib=mib):
                    _, _, result = relocate(self.code, tree, prepare=lambda _: tree,
                                            memory_mib=mib, excluded=(start, size))
                    path.write_bytes(result)
                    self.assertEqual(cells(path, "/memory@60000000", "reg"),
                                     (0x60000000, start - 0x60000000, start + size,
                                      0x60000000 + (mib << 20) - start - size))

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires board kernel and QEMU")
    def test_preserve_trust_gap(self):
        build = Path(os.environ["EARLY_QEMU_BUILD"])
        with redirect_stdout(io.StringIO()) as output:
            early(build, full_stock=Path(os.environ["STOCK_DTB"]),
                  loader_fdt=Path(os.environ["SD_SELECTOR"]), rockchip_fixups=True, trust_gap=True)
        for stage in ("post-XBC", "pre-IRQ"):
            self.assertEqual(output.getvalue().count(stage + ": excluded 4096 pages at 0x68400000"), 2)
        for gap in ((0x61000000, 4096), (0x68400000, 1), (0x68400000, 0), (0x9ffff000, 8192)):
            with self.subTest(gap=gap), self.assertRaisesRegex(ValueError, "invalid DRAM exclusion"):
                relocate(self.code, self.tree, prepare=lambda _: self.tree, excluded=gap)

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires board kernel and QEMU")
    def test_guest_argument_override(self):
        with redirect_stdout(io.StringIO()) as output:
            early(Path(os.environ["EARLY_QEMU_BUILD"]), full_stock=Path(os.environ["STOCK_DTB"]),
                  loader_fdt=Path(os.environ["SD_SELECTOR"]), rockchip_fixups=True)
        log = output.getvalue()
        self.assertEqual(log.count("ARM loader fixed FDT"), 3)
        self.assertEqual(log.count("XBC nodes=5, bytes=103"), 2)
        self.assertIn("reserved=0x62000000+8388608, XBC nodes=0, bytes=0", log)

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD") and os.getenv("EARLY_QEMU_PRODUCT"),
                         "requires board kernel, QEMU and Android product")
    def test_android_sd_after_loader_setup(self):
        with redirect_stdout(io.StringIO()) as output:
            early(Path(os.environ["EARLY_QEMU_BUILD"]), full_stock=Path(os.environ["STOCK_DTB"]),
                  loader_fdt=Path(os.environ["SD_SELECTOR"]), rockchip_fixups=True,
                  product=Path(os.environ["EARLY_QEMU_PRODUCT"]), synthetic_sd=True,
                  loader_entry=True)
        self.assertEqual(output.getvalue().count("ARM bootrk handoff preserved r0=0 r1=3066"), 2)
        self.assertIn("Mounted synthetic /metadata rw and /system ro", output.getvalue())
        self.assertIn("Wrong boot UUID rejected", output.getvalue())

    def test_bad_tree(self):
        with self.assertRaisesRegex(ValueError, "invalid FDT"):
            relocate(self.code, self.tree[:-1])


if __name__ == "__main__":
    unittest.main()
