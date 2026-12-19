"""Compare the camera graph with private board data and public source checkouts."""
import os
from pathlib import Path
import re
import subprocess
import unittest

from check_radio import cells


class CameraTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("CAMERA_DTB") and os.getenv("STOCK_DTB"), "requires both trees")
    def test_graph(self):
        old, new = (Path(os.environ[key]) for key in ("STOCK_DTB", "CAMERA_DTB"))
        host = "/video-capture@1010a000"
        for key in ("reg", "interrupts"):
            self.assertEqual(cells(old, "/cif@1010a000", key), cells(new, host, key))
        for node in (host, "/i2c@20072000/camera@31", "/i2c@20072000/camera@3c"):
            self.assertEqual(subprocess.check_output(["fdtget", new, node, "status"]), b"disabled\n")
        for model, addr, front in (("gc0329", 0x31, 1), ("gc2145", 0x3c, 0)):
            vendor = "/rk3126_cif_sensor/" + model
            node = f"/i2c@20072000/camera@{addr:x}"
            self.assertEqual(cells(old, vendor, "i2c_add"), (2 * addr,))
            self.assertEqual(cells(new, node, "reg"), (addr,))
            self.assertEqual(cells(old, vendor, "i2c_chl"), (0,))
            self.assertEqual(cells(old, vendor, "cif_chl"), (0,))
            self.assertEqual(cells(old, vendor, "is_front"), (front,))
            self.assertEqual(cells(new, node, "orientation"), (1 - front,))
            self.assertEqual(cells(old, vendor, "orientation"), cells(new, node, "rotation"))
            self.assertEqual(cells(old, vendor, "rockchip,axp_powerdown"), (2 - front,))
            self.assertEqual(cells(old, vendor, "pwdn_active"), (1,))
            self.assertEqual(cells(old, vendor, "mclk_rate"), (24,))
        a = host + "/port/endpoint"
        b = "/i2c@20072000/camera@31/port/endpoint"
        for source, target in ((a, b), (b, a)):
            self.assertEqual(cells(new, source, "remote-endpoint"), cells(new, target, "phandle"))
            for key, value in (("bus-width", 8), ("hsync-active", 1), ("vsync-active", 1), ("pclk-sample", 1)):
                self.assertEqual(cells(new, source, key), (value,))

    @unittest.skipUnless(os.getenv("STOCK_DTB"), "requires vendor tree")
    def test_clock_mux(self):
        old = Path(os.environ["STOCK_DTB"])
        bank = "/clocks/clock_regs/clk_sel_cons/sel-con@00b8"
        mux = bank + "/clk_cif_out_mux"
        oscillator = "/clocks/fixed_rate_cons/xin24m"
        self.assertEqual(cells(old, bank, "reg"), (0x44 + 29 * 4, 4))
        self.assertEqual(cells(old, mux, "rockchip,bits"), (7, 1))
        self.assertEqual(cells(old, mux, "clocks"),
                         cells(old, bank + "/clk_cif_pll_mux", "phandle") + cells(old, oscillator, "phandle"))
        self.assertEqual(cells(old, oscillator, "clock-frequency"), (24000000,))
        self.assertEqual(cells(old, bank + "/clk_cif_out_div", "rockchip,bits"), (2, 5))
        patch = (Path(__file__).parent / "kernel/mid4x10-cif-clock.patch").read_text()
        self.assertIn('"sclk_cif_src", "xin24m"', patch)
        self.assertIn('+\t\t\tRK2928_CLKSEL_CON(29), 7, 1, MFLAGS)', patch)

    @unittest.skipUnless(os.getenv("LEGACY_CIF") and os.getenv("CAMERA_KERNEL"), "requires CIF sources")
    def test_parallel_registers(self):
        legacy = Path(os.environ["LEGACY_CIF"]).read_text(encoding="latin-1")
        source = Path(os.environ["CAMERA_KERNEL"]) / "drivers/media/platform/rockchip/rkcif"
        modern = (source / "rkcif-capture-dvp.c").read_text()
        table = modern.split("rkcif_px30_vip_dvp_match_data = {")[1].split("};")[0]
        regs = re.findall(r"\[RKCIF_DVP_(\w+)\] = (0x[0-9a-f]+)", table)
        self.assertEqual(len(regs), 15)
        for key, value in regs:
            match = re.search(r"#define\s+CIF_CIF_" + key + r"\s+(0x[0-9a-f]+)", legacy)
            self.assertIsNotNone(match, key)
            self.assertEqual(int(match[1], 16), int(value, 16), key)
