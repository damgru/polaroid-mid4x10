"""Compile the passive panel timing and optionally compare the private vendor DTB."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from check_stock import TIMING, check_board


def cell(path, node, key):
    return int(subprocess.check_output(["fdtget", "-t", "u", path, node, key]))


@unittest.skipUnless(shutil.which("dtc") and shutil.which("fdtget"), "requires dtc and fdtget")
class PanelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = Path(tmp.name) / "panel.dtb"
        source = '/dts-v1/; / { panel { /include/ "mid4x10-panel-timing.dtsi" }; };'
        subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", self.tree],
                       input=source, text=True, cwd=Path(__file__).parent / "kernel", check=True)
        keys = subprocess.check_output(["fdtget", "-p", self.tree, "/panel/panel-timing"],
                                       text=True).split()
        self.mode = {key: cell(self.tree, "/panel/panel-timing", key) for key in keys}

    def test_running_mode(self):
        m = self.mode
        self.assertEqual((m["hactive"], m["vactive"]), (1024, 600))
        self.assertEqual(m["clock-frequency"], 39600000)
        totals = [sum(m[axis + field] for field in ("active", "front-porch", "sync-len",
                                                    "back-porch")) for axis in "hv"]
        self.assertEqual(totals, [1152, 616])
        self.assertEqual(round(m["clock-frequency"] / (totals[0] * totals[1])), 56)
        for key in ("hsync-active", "vsync-active", "de-active", "pixelclk-active"):
            self.assertEqual(m[key], 0)

    @unittest.skipUnless(os.getenv("STOCK_DTB"), "set STOCK_DTB for board comparison")
    def test_only_clock_differs(self):
        stock = Path(os.environ["STOCK_DTB"])
        check_board(stock.read_bytes())
        self.assertEqual(cell(stock, "/display-timings", "native-mode"),
                         cell(stock, TIMING, "phandle"))
        for key, value in self.mode.items():
            with self.subTest(key=key):
                expected = 42000000 if key == "clock-frequency" else value
                self.assertEqual(cell(stock, TIMING, key), expected)
