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
                ("/radio-gpio", "status", "s", ["okay"]),
            ):
                tree.write_bytes(source.read_bytes())
                subprocess.run(["fdtput", "-t", kind, tree, node, prop, *values], check=True)
                with self.subTest(node=node), self.assertRaises(ValueError):
                    check_power(stock, tree)
