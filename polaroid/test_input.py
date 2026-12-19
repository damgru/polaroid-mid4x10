import os
from pathlib import Path
import re
import subprocess
import unittest


BOARD = os.getenv("INPUT_DTB")
STOCK = os.getenv("STOCK_DTB")
PRODUCT = os.getenv("INPUT_PRODUCT")


def cells(tree, node, key):
    return [int(value) for value in subprocess.check_output(
        ["fdtget", "-tu", tree, node, key], text=True).split()]


def string(tree, node, key):
    return subprocess.check_output(["fdtget", "-ts", tree, node, key], text=True).strip()


@unittest.skipUnless(BOARD and STOCK, "set INPUT_DTB and STOCK_DTB")
class InputTreeTest(unittest.TestCase):
    def test_adc(self):
        old = "/adc@2006c000"
        adc = "/saradc@2006c000"
        self.assertEqual(cells(STOCK, old, "reg"), cells(BOARD, adc, "reg"))
        self.assertEqual(string(BOARD, adc, "status"), "okay")
        self.assertEqual(cells(STOCK, old + "/key", "io-channels"), cells(STOCK, old, "phandle") + [2])
        self.assertEqual(cells(BOARD, "/adc-keys", "io-channels"), cells(BOARD, adc, "phandle") + [2])
        ref = cells(STOCK, old, "rockchip,adc-vref")[0] * 1000
        self.assertEqual(ref, 1800000)
        self.assertEqual(cells(BOARD, adc, "vref-supply"), cells(BOARD, "/regulator-adc-ref", "phandle"))
        for limit in ("min", "max"):
            self.assertEqual(cells(BOARD, "/regulator-adc-ref", f"regulator-{limit}-microvolt"), [ref])
        self.assertEqual(cells(BOARD, "/adc-keys", "keyup-threshold-microvolt"), [ref])
        for vendor, name in (("vol-up", "volume-up"), ("vol-down", "volume-down"), ("back", "back")):
            before = f"{old}/key/{vendor}-key"
            after = f"/adc-keys/button-{name}"
            count, = cells(STOCK, before, "rockchip,adc_value")
            self.assertEqual(cells(BOARD, after, "linux,code"), cells(STOCK, before, "linux,code"))
            self.assertEqual(cells(BOARD, after, "press-threshold-microvolt"), [round(count * ref / 1024)])

    def test_power(self):
        for tree, bank, key, wake in (
                (STOCK, "/pinctrl@20008000/gpio2@20084000", "/adc@2006c000/key/power-key", "gpio-key,wakeup"),
                (BOARD, "/pinctrl/gpio@20084000", "/gpio-keys/button-power", "wakeup-source")):
            self.assertEqual(cells(tree, key, "gpios"), cells(tree, bank, "phandle") + [10, 1])
            self.assertEqual(cells(tree, key, "linux,code"), [116])
            self.assertEqual(cells(tree, key, wake), [])
        pin = "/pinctrl/buttons/power-button"
        self.assertEqual(cells(BOARD, "/gpio-keys", "pinctrl-0"), cells(BOARD, pin, "phandle"))
        self.assertEqual(cells(BOARD, pin, "rockchip,pins")[:3], [2, 10, 0])

    def test_motion(self):
        bus = "/i2c@2005a000"
        stock = bus + "/sensor@3d"
        new = bus + "/accelerometer@3d"
        self.assertEqual(string(STOCK, stock, "compatible"), "gs_stk8312")
        self.assertEqual(cells(STOCK, stock, "irq_enable"), [0])
        self.assertEqual(cells(STOCK, stock, "layout"), [6])
        self.assertEqual(string(BOARD, bus, "status"), "okay")
        self.assertEqual(string(BOARD, new, "compatible"), "sensortek,stk8312")
        self.assertEqual(cells(BOARD, new, "reg"), cells(STOCK, stock, "reg"))
        self.assertNotIn("interrupts", subprocess.check_output(["fdtget", "-p", BOARD, new], text=True))

    @unittest.skipUnless(PRODUCT, "set INPUT_PRODUCT to the AOSP mid4x10 product output")
    def test_android_key_layout(self):
        root = Path(PRODUCT).resolve().parents[3]
        layout = (root / "frameworks/base/data/keyboards/Generic.kl").read_text()
        for key, action in (("volume-up", "VOLUME_UP"), ("volume-down", "VOLUME_DOWN"),
                            ("back", "BACK"), ("power", "POWER")):
            group = "gpio" if key == "power" else "adc"
            code, = cells(BOARD, f"/{group}-keys/button-{key}", "linux,code")
            self.assertRegex(layout, re.compile(rf"^key\s+{code}\s+{action}\b", re.MULTILINE))
