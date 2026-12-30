"""Use synthetic configuration records. Never store a board-specific Bluetooth blob."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from check_radio import cells, check_pins, check_power, check_uart


def config(body):
    return struct.pack("<IH", 0x8723ab55, len(body)) + body


def uart(speed=0x04928002, flow=4):
    return struct.pack("<HBI8xB", 12, 13, speed, flow)


class RadioTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("WLAN_TIMING"), "requires newly built radio and SD DTBs")
    def test_wlan_delays(self):
        for key in ("RADIO_DTB", "NETWORK_DTB"):
            tree = Path(os.environ[key])
            node = "/wlan-pwrseq"
            with self.subTest(profile=key):
                self.assertEqual(cells(tree, node, "post-power-on-delay-ms"), (100,))
                self.assertEqual(cells(tree, node, "power-off-delay-us"), (100000,))
                self.assertEqual(cells(tree, "/mmc@10218000", "mmc-pwrseq"), cells(tree, node, "phandle"))
                self.assertEqual(subprocess.check_output(["fdtget", tree, node, "compatible"]).strip(),
                                 b"mmc-pwrseq-simple")

    @unittest.skipUnless(os.getenv("WLAN_TIMING"), "requires newly built radio and SD DTBs")
    def test_speaker_pin_isolation(self):
        from sd_boot import board_tree
        from uuid import uuid4

        node = "/mmc@10218000"
        group = "/pinctrl/sdio/sdio-"
        for key in ("RADIO_DTB", "NETWORK_DTB"):
            tree = Path(os.environ[key])
            refs = cells(tree, node, "pinctrl-0")
            self.assertEqual(len(refs), 3)
            for name in ("cmd", "clk", "bus4"):
                values = cells(tree, group + name, "rockchip,pins")
                self.assertNotIn((0, 30), zip(values[::4], values[1::4]))

        tree = Path(os.environ["NETWORK_DTB"])
        refs = cells(tree, node, "pinctrl-0")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "legacy.dtb"
            out = Path(tmp) / "packed.dtb"
            src.write_bytes(tree.read_bytes())

            def put(path, key, *data):
                subprocess.run(["fdtput", "-t", "u", src, path, key, *map(str, data)], check=True)

            put(group + "pwren", "phandle", 65535)
            put(node, "pinctrl-0", 65535, *refs)
            before = src.read_bytes()
            board_tree(src, out, str(uuid4()))
            self.assertEqual(src.read_bytes(), before)
            self.assertEqual(cells(out, node, "pinctrl-0"), refs)
            self.assertEqual(subprocess.check_output(["fdtget", out, node, "status"]).strip(), b"disabled")
            put(node, "pinctrl-0", refs[0], *refs)
            with self.assertRaisesRegex(ValueError, "legacy SDIO power pin"):
                board_tree(src, out, str(uuid4()))
            put(node, "pinctrl-0", *refs)
            for name in ("cmd", "clk", "bus4"):
                values = cells(tree, group + name, "rockchip,pins")
                put(group + name, "rockchip,pins", 0, 30, 1, *values[3:])
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "SDIO bus pins"):
                    board_tree(src, out, str(uuid4()))
                put(group + name, "rockchip,pins", *values)

    @unittest.skipUnless(os.getenv("STOCK_RADIO_IDLE"), "needs the filtered private idle observation")
    def test_stock_idle(self):
        from check_radio import check_stock_idle
        data = Path(os.environ["STOCK_RADIO_IDLE"]).read_bytes()
        check_stock_idle(data)
        check_stock_idle(data.replace(b"\r\n", b"\n"))
        for old, new in ((b"B723", b"B724"), (b"74250000", b"0"), (b"sdio0_clk", b"sdio0_cmd"),
                         (b"wireless-bluetooth.19", b"20064000.serial"), (b"spk_ctl", b"pwren"),
                         (b"out hi", b"out lo"), (b"SDIO", b"SDIO\nSDIO")):
            with self.subTest(field=old), self.assertRaises(ValueError):
                check_stock_idle(data.replace(old, new, 1))

    def test_both_1500000_encodings(self):
        for speed in (0x04928002, 0x01128002):
            check_uart(config(b"\x20\0\x01\xff" + uart(speed)))

    def test_reject_incomplete_or_different_settings(self):
        for invalid in (b"", config(b""), config(uart())[:-1], config(uart()[:-1]),
                        config(uart(0x00005004)), config(uart(flow=0)), config(uart() * 2),
                        config(uart() + b"\0"), config(b"\x0c\x00\x01\xff")):
            with self.subTest(length=len(invalid)), self.assertRaises(ValueError):
                check_uart(invalid)

    @unittest.skipUnless(os.getenv("STOCK_DTB") and os.getenv("RADIO_DTB"),
                         "set STOCK_DTB and RADIO_DTB for board comparison")
    def test_radio_pins(self):
        check_pins(Path(os.environ["STOCK_DTB"]), Path(os.environ["RADIO_DTB"]))

    @unittest.skipUnless(os.getenv("STOCK_DTB") and os.getenv("PMIC_DTB"),
                         "set STOCK_DTB and PMIC_DTB for power connection tests")
    def test_power_lines(self):
        stock, source = Path(os.environ["STOCK_DTB"]), Path(os.environ["PMIC_DTB"])
        check_power(stock, source)
        gpio, = cells(source, "/radio-gpio", "phandle")
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "changed.dtb"
            for node, prop, kind, values in (
                ("/wlan-pwrseq", "reset-gpios", "u", [str(gpio), "1", "1"]),
                ("/serial@20064000/bluetooth", "enable-gpios", "u", [str(gpio), "1", "1"]),
                ("/i2c@20072000/pmic@34", "interrupts", "u", ["9", "2"]),
                ("/mmc@10218000", "vqmmc-supply", "u", ["1"]),
                ("/radio-gpio", "status", "s", ["okay"]),
            ):
                tree.write_bytes(source.read_bytes())
                subprocess.run(["fdtput", "-t", kind, tree, node, prop, *values], check=True)
                with self.subTest(node=node), self.assertRaises(ValueError):
                    check_power(stock, tree)

    @unittest.skipUnless(os.getenv("STOCK_DTB") and os.getenv("NETWORK_DTB"),
                         "set STOCK_DTB and NETWORK_DTB for the SD network profile")
    def test_sd_radio_isolation(self):
        from check_radio import check_radio_power
        from sd_boot import board_tree
        from uuid import uuid4

        stock = Path(os.environ["STOCK_DTB"])
        tree = Path(os.environ["NETWORK_DTB"])
        check_pins(stock, tree)
        check_radio_power(stock, tree)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "packed.dtb"
            identity = str(uuid4())
            _, args = board_tree(tree, output, identity)
            self.assertIn("firmware_class.path=/vendor/firmware", args.split())
            for node in ("/radio-gpio", "/wlan-pwrseq", "/i2c@20072000", "/i2c@20072000/pmic@34",
                         "/serial@20064000", "/serial@20064000/bluetooth", "/mmc@10218000"):
                changed = Path(tmp) / "active.dtb"
                changed.write_bytes(tree.read_bytes())
                subprocess.run(["fdtput", "-t", "s", changed, node, "status", "okay"], check=True)
                with self.subTest(node=node), self.assertRaises(ValueError):
                    board_tree(changed, output, identity)
                with self.subTest(handoff=node), self.assertRaisesRegex(ValueError, "active node"):
                    check_radio_power(stock, changed)

            for key, values in (("sdio_vref", ["1800"]), ("vqmmc-supply", ["1"]),
                                ("vqmmc2-supply", ["1"]), ("voltage-ranges", ["1700", "1950"]),
                                ("sd-uhs-sdr50", [])):
                changed = Path(tmp) / "voltage.dtb"
                changed.write_bytes(tree.read_bytes())
                subprocess.run(["fdtput", "-t", "u", changed, "/mmc@10218000", key, *values], check=True)
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "unverified SDIO voltage"):
                    board_tree(changed, output, identity)
