"""Integration checks with compiled DTBs, outside the source tree."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from check_snapshot import BUS, GROUP, PMIC, cells, check_snapshot


@unittest.skipUnless(os.getenv("SNAPSHOT_DTB"), "requires the RK3126 snapshot DTB")
class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tree = Path(os.environ["SNAPSHOT_DTB"])
        check_snapshot(self.tree)

    @unittest.skipUnless(os.getenv("STOCK_DTB"), "requires private factory DTB")
    def test_controller_and_pin_order(self):
        stock = Path(os.environ["STOCK_DTB"])
        for prop in ("reg", "interrupts"):
            self.assertEqual(cells(stock, BUS, prop), cells(self.tree, BUS, prop))
        self.assertEqual(cells(stock, BUS + "/axp192@34", "reg"), cells(self.tree, PMIC, "reg"))
        pins = cells(self.tree, GROUP, "rockchip,pins")
        # Vendor configuration lists SDA before SCL. Linux lists SCL first.
        for index, line in enumerate(("sda", "scl")):
            group = "/pinctrl@20008000/gpio0_i2c0/i2c0-" + line
            self.assertEqual(cells(stock, group, "phandle"), (cells(stock, BUS, "pinctrl-0")[index],))
            pin, = cells(stock, group, "rockchip,pins")
            start = 4 * (1 - index)
            self.assertEqual((pin >> 8, pin & 15), (10, 1))
            self.assertEqual(pins[start:start + 3], (0, (pin >> 4) & 15, 1))

    @unittest.skipUnless(os.getenv("SD_SNAPSHOT_BUILD"), "requires diskless probe tree")
    def test_isolated_mux(self):
        src = Path(os.environ["SD_SNAPSHOT_BUILD"]) / "rk3126-midb147pce51-probe.dtb"
        check_snapshot(src, iomux=True)
        with self.assertRaises(ValueError):
            check_snapshot(self.tree, iomux=True)
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "mux.dtb"
            for args in (["s", BUS, "status", "okay"],
                         ["s", "/serial@20064000", "status", "okay"],
                         ["s", "/mmc@10218000", "status", "okay"],
                         ["x", "/syscon@20008000", "reg", "20000000", "1000"]):
                tree.write_bytes(src.read_bytes())
                subprocess.run(["fdtput", "-t", args[0], tree, *args[1:]], check=True)
                with self.subTest(args=args), self.assertRaises(ValueError):
                    check_snapshot(tree, iomux=True)

    def test_reject_unsafe_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "changed.dtb"
            for args in (
                ["-c", BUS + "/rtc@51"],
                ["-t", "s", PMIC, "compatible", "polaroid,mid4x10-axp192-snapshot", "x-powers,axp192"],
                ["-t", "u", PMIC, "interrupts", "9", "8"],
                ["-t", "u", BUS, "clock-frequency", "400000"],
                ["-t", "u", BUS, "pinctrl-0", "1"],
                ["-t", "s", "/mmc@1021c000", "status", "okay"],
            ):
                tree.write_bytes(self.tree.read_bytes())
                pos = args.index("-c") + 1 if "-c" in args else 2
                subprocess.run(["fdtput", *args[:pos], tree, *args[pos:]], check=True)
                with self.subTest(args=args), self.assertRaises(ValueError):
                    check_snapshot(tree)
