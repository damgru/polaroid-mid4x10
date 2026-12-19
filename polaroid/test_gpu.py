"""Cross-check the optional SD graphics build against stock Mali resources."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from check_radio import cells
from sd_boot import board_tree


def prop(tree, node, key):
    return subprocess.check_output(["fdtget", tree, node, key], text=True).split()


@unittest.skipUnless(os.getenv("GPU_DTB") and os.getenv("STOCK_DTB"), "requires both GPU and stock DTBs")
class MaliTest(unittest.TestCase):
    def setUp(self):
        self.stock = Path(os.environ["STOCK_DTB"])
        self.tree = Path(os.environ["GPU_DTB"])
        self.node = "/gpu@10090000"

    def test_mali400_mp2(self):
        self.assertEqual(prop(self.stock, "/gpu", "compatible"), ["arm,mali400"])
        self.assertIn("arm,mali-400", prop(self.tree, self.node, "compatible"))
        base, length = cells(self.tree, self.node, "reg")
        self.assertEqual((base, length), (0x10090000, 0x10000))
        regs = cells(self.stock, "/gpu", "reg")
        names = prop(self.stock, "/gpu", "reg-names")
        offsets = dict(zip(names, (addr - base for addr in regs[::2]), strict=True))
        self.assertEqual(offsets, {"Mali_L2": 0x1000, "Mali_GP": 0, "Mali_GP_MMU": 0x3000,
                                   "Mali_PP0": 0x8000, "Mali_PP0_MMU": 0x4000,
                                   "Mali_PP1": 0xa000, "Mali_PP1_MMU": 0x5000})
        for name, size in zip(names, regs[1::2], strict=True):
            self.assertLessEqual(offsets[name] + size, length)
        self.assertEqual(prop(self.tree, self.node, "interrupt-names"),
                         ["gp", "gpmmu", "pp0", "ppmmu0", "pp1", "ppmmu1"])
        self.assertEqual(cells(self.stock, "/gpu", "interrupts"),
                         cells(self.tree, self.node, "interrupts"))
        self.assertEqual(prop(self.tree, self.node, "clock-names"), ["bus", "core"])
        clocks = cells(self.tree, self.node, "clocks")
        self.assertEqual(clocks[:2], clocks[2:])

    def test_shared_supply_and_frequency_limits(self):
        self.assertEqual(prop(self.stock, "/dvfs/vd_logic", "regulator_name"), ["vdd_logic"])
        stock = cells(self.stock, "/dvfs/vd_logic/pd_gpu/clk_gpu", "operating-points")
        self.assertEqual(stock, (200000, 1200000, 300000, 1200000, 400000, 1200000))
        table = "/opp-table-1"
        self.assertEqual(cells(self.tree, self.node, "operating-points-v2"),
                         cells(self.tree, table, "phandle"))
        nodes = subprocess.check_output(["fdtget", "-l", self.tree, table], text=True).split()
        rates = [200000000, 297000000, 400000000]
        self.assertCountEqual(nodes, [f"opp-{hz}" for hz in rates])
        for hz in rates:
            node = f"{table}/opp-{hz}"
            self.assertEqual(cells(self.tree, node, "opp-hz"), (0, hz))
            self.assertEqual(cells(self.tree, node, "opp-microvolt"), (1200000,))
        for node in (self.node, "/panel", "/backlight", "/lvds", "/display-subsystem"):
            self.assertEqual(prop(self.tree, node, "status"), ["disabled"])
        self.assertNotIn(b"mali-supply", subprocess.check_output(
            ["fdtget", "-p", self.tree, self.node]).split())


@unittest.skipUnless(os.getenv("IOMMU_DTB") and os.getenv("STOCK_DTB"), "requires MMU and stock DTBs")
class DisplayTranslationTest(unittest.TestCase):
    def setUp(self):
        self.stock = Path(os.environ["STOCK_DTB"])
        self.tree = Path(os.environ["IOMMU_DTB"])
        self.vop = "/vop@1010e000"
        self.mmu = "/iommu@1010e300"

    def test_vop_resources(self):
        self.assertEqual(cells(self.stock, "/lcdc@1010e000", "rockchip,iommu-enabled"), (1,))
        for key in ("reg", "interrupts"):
            self.assertEqual(cells(self.stock, "/vop_mmu", key), cells(self.tree, self.mmu, key))
        start, length = cells(self.tree, self.vop, "reg")
        self.assertEqual(cells(self.tree, self.mmu, "reg"), (start + length, 0x100))
        self.assertEqual(cells(self.tree, self.vop, "iommus"), cells(self.tree, self.mmu, "phandle"))
        self.assertEqual(cells(self.tree, self.mmu, "#iommu-cells"), (0,))
        for key in ("interrupts", "power-domains"):
            self.assertEqual(cells(self.tree, self.mmu, key), cells(self.tree, self.vop, key))
        clocks = cells(self.tree, self.vop, "clocks")
        self.assertEqual(prop(self.tree, self.vop, "clock-names"), ["aclk_vop", "dclk_vop", "hclk_vop"])
        self.assertEqual(prop(self.tree, self.mmu, "clock-names"), ["aclk", "iface"])
        self.assertEqual(cells(self.tree, self.mmu, "clocks"), clocks[:2] + clocks[4:])

    def test_reject_early_enable_and_misrouting(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "candidate.dtb"
            out = Path(tmp) / "packed.dtb"
            board_tree(self.tree, out, str(uuid4()))
            for node in (self.vop, self.mmu, "/video-codec@10106000", "/iommu@10106800"):
                src.write_bytes(self.tree.read_bytes())
                subprocess.run(["fdtput", "-t", "s", src, node, "status", "okay"], check=True)
                with self.assertRaisesRegex(ValueError, "DMA enabled"):
                    board_tree(src, out, str(uuid4()))
            src.write_bytes(self.tree.read_bytes())
            subprocess.run(["fdtput", "-t", "u", src, self.vop, "iommus", "0"], check=True)
            with self.assertRaisesRegex(ValueError, "translation unit"):
                board_tree(src, out, str(uuid4()))
