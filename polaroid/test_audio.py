"""Check the internal HiFi path against stock RK3126 resources."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from check_radio import cells
from sd_boot import board_tree


@unittest.skipUnless(os.getenv("AUDIO_DTB") and os.getenv("STOCK_DTB"), "requires audio and stock DTBs")
class AudioTest(unittest.TestCase):
    def setUp(self):
        self.stock = Path(os.environ["STOCK_DTB"])
        self.tree = Path(os.environ["AUDIO_DTB"])
        self.i2s = "/i2s@10220000"
        self.codec = "/codec@20030000"

    def test_internal_bus(self):
        stock_bus = "/i2s0@10220000"
        for key in ("reg", "interrupts"):
            self.assertEqual(cells(self.stock, stock_bus, key), cells(self.tree, self.i2s, key))
        self.assertEqual(cells(self.stock, stock_bus, "sdi_source"), (1,))
        self.assertEqual(cells(self.stock, stock_bus, "dmas")[1::2], (0, 1))
        self.assertEqual(cells(self.tree, self.i2s, "dmas")[1::2], (0, 1))
        self.assertEqual(cells(self.tree, self.i2s, "rockchip,playback-channels"), (2,))
        pins = subprocess.check_output(["fdtget", "-p", self.tree, self.i2s], text=True).split()
        self.assertNotIn("pinctrl-0", pins)
        for part, node in (("cpu", self.i2s), ("codec", self.codec)):
            self.assertEqual(cells(self.tree, "/sound/simple-audio-card," + part, "sound-dai"),
                             cells(self.tree, node, "phandle"))
        self.assertEqual(cells(self.tree, "/sound", "simple-audio-card,mclk-fs"), (256,))
        self.assertEqual(cells(self.tree, self.codec, "clocks")[2:],
                         cells(self.tree, self.i2s, "clocks")[:2])

    def test_analog_settings(self):
        for key in ("reg", "spk-mute-delay", "hp-mute-delay", "rk312x_for_mid", "is_rk3128",
                    "codec_hp_det", "spk_volume", "hp_volume", "capture_volume"):
            self.assertEqual(cells(self.tree, self.codec, key), cells(self.stock, self.codec, key))
        self.assertEqual(cells(self.tree, self.codec, "gpio_debug"), (0,))
        self.assertEqual(cells(self.stock, self.codec, "spk_use_axp"), (1,))
        props = subprocess.check_output(["fdtget", "-p", self.tree, self.codec], text=True).split()
        self.assertNotIn("spk-ctl-gpios", props)

    def test_reject_early_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "candidate.dtb"
            out = Path(tmp) / "packed.dtb"
            board_tree(self.tree, out, str(uuid4()))
            for node in (self.i2s, "/i2s@10200000", self.codec, "/sound"):
                with self.subTest(node=node):
                    src.write_bytes(self.tree.read_bytes())
                    subprocess.run(["fdtput", "-t", "s", src, node, "status", "okay"], check=True)
                    with self.assertRaisesRegex(ValueError, "audio path enabled"):
                        board_tree(src, out, str(uuid4()))
