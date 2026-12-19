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

    @unittest.skipUnless(os.getenv("DISPLAY_DTB"), "set DISPLAY_DTB for DRM graph checks")
    def test_isolated_display(self):
        tree = Path(os.environ["DISPLAY_DTB"])
        for node in ("display-subsystem", "vop@1010e000", "lvds", "phy@20038000",
                     "regulator-panel", "panel", "backlight", "pwm@20050000",
                     "mmc@10214000", "mmc@10218000", "mmc@1021c000"):
            self.assertEqual(subprocess.check_output(
                ["fdtget", tree, "/" + node, "status"]).strip(), b"disabled")
        for a, b in (("/vop@1010e000/port/endpoint@2", "/lvds/ports/port@0/endpoint"),
                     ("/lvds/ports/port@1/endpoint", "/panel/port/endpoint")):
            self.assertEqual(cell(tree, a, "remote-endpoint"), cell(tree, b, "phandle"))
            self.assertEqual(cell(tree, b, "remote-endpoint"), cell(tree, a, "phandle"))
        for node, prop, endpoint in (("/panel", "power-supply", "/regulator-panel"),
                                     ("/panel", "backlight", "/backlight"),
                                     ("/lvds", "phys", "/phy@20038000")):
            self.assertEqual(cell(tree, node, prop), cell(tree, endpoint, "phandle"))
        self.assertEqual(subprocess.check_output(
            ["fdtget", tree, "/panel", "data-mapping"]).strip(), b"jeida-18")
        for key, value in self.mode.items():
            self.assertEqual(cell(tree, "/panel/panel-timing", key), value)

    @unittest.skipUnless(os.getenv("DISPLAY_DTB") and os.getenv("STOCK_DTB"),
                         "set DISPLAY_DTB and STOCK_DTB for power and PWM checks")
    def test_display_wiring(self):
        stock, tree = (Path(os.environ[key]) for key in ("STOCK_DTB", "DISPLAY_DTB"))

        def cells(path, node, key):
            return list(map(int, subprocess.check_output(
                ["fdtget", "-tu", path, node, key]).split()))

        self.assertEqual(cell(stock, TIMING, "screen-type"), 2)
        self.assertEqual(cell(stock, TIMING, "out-face"), 0x21)
        self.assertEqual(cell(stock, TIMING, "lvds-format"), 2)
        lcd = "/lcdc@1010e000/power_ctr/lcd_en"
        power = "/regulator-panel"
        for path, bank, node, key in (
            (stock, "/pinctrl@20008000/gpio0@2007c000", lcd, "gpios"),
            (tree, "/pinctrl/gpio@2007c000", power, "gpio"),
        ):
            self.assertEqual(cells(path, node, key), [cell(path, bank, "phandle"), 27, 1])
        self.assertNotIn(b"enable-active-high", subprocess.check_output(
            ["fdtget", "-p", tree, power]).split())
        self.assertEqual(cell(tree, power, "startup-delay-us"),
                         1000 * cell(stock, lcd, "rockchip,delay"))
        light = "/backlight"
        for path, flags in ((stock, []), (tree, [0])):
            self.assertEqual(cells(path, light, "pwms"),
                             [cell(path, "/pwm@20050000", "phandle"), 0, 25000] + flags)
            self.assertEqual(cell(path, light, "default-brightness-level"), 128)
        self.assertEqual(cells(stock, light, "brightness-levels"), list(range(256)))
        self.assertEqual(cells(tree, light, "brightness-levels"), [0, 255])
        self.assertEqual(cell(tree, light, "num-interpolated-steps"), 255)
