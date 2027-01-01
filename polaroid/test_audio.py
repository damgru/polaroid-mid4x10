"""Check the internal HiFi path against stock RK3126 resources."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4
import xml.etree.ElementTree as ET

from check_radio import cells
from check_stock import read_local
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
        gpio0 = cells(self.stock, "/pinctrl@20008000/gpio0@2007c000", "phandle")
        self.assertEqual(cells(self.stock, self.codec, "spk_ctl_io"), gpio0 + (30, 0))
        self.assertEqual(cells(self.stock, self.codec, "boot_depop"), (1,))
        self.assertEqual(cells(self.stock, self.codec, "pa_enable_time"), (1000,))
        for prefix in ("spk", "hp"):
            for suffix in ("-ctl-gpio", "-ctl-gpios", "_ctl_io"):
                self.assertNotIn(prefix + suffix, props)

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


@unittest.skipUnless(os.getenv("AUDIO_BUILD"), "requires build-codec.sh output")
class CodecTest(unittest.TestCase):
    def setUp(self):
        self.driver = Path(os.environ["AUDIO_BUILD"]) / "mid4x10-codec"

    def test_capture_register_failures(self):
        self.check_register_failures("capture", "voice_call")

    def test_playback_register_failures(self):
        self.check_register_failures("playback", "capture")

    @staticmethod
    def power_callbacks(source):
        constants = [line for line in source.splitlines() if line.startswith("#define")
                     and line.split()[1] in {"OUT_VOLUME", "CAP_VOL", "WITH_CAP", "RK312x_CODEC_WORK_POWER_UP",
                                             "RK312x_CODEC_PLAYBACK", "RK312x_CODEC_CAPTURE", "RK312x_CODEC_INCALL"}]
        power = source[source.index("static struct rk312x_reg_val_typ playback_power_up_list"):
                       source.index("static void  rk312x_codec_capture_work")]
        return [*constants, power]

    def check_register_failures(self, route, following):
        source = read_local(self.driver / "rk312x_codec.c", 512 * 1024).decode()
        controls = source[source.index(f"static int rk312x_{route}_path_get("):
                          source.index(f"static int rk312x_{following}_path_get(")]
        harness = Path(__file__).parent / f"kernel/codec_{route}_test.c"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / f"{route}.inc").write_text("\n".join([*self.power_callbacks(source), controls]))
            exe = Path(tmp) / f"{route}-test"
            subprocess.run(["cc", "-std=c11", "-Werror", "-I", tmp, "-I", self.driver,
                            harness, "-o", exe], check=True)
            subprocess.run([exe], check=True)

    def test_driver_lifecycle(self):
        source = read_local(self.driver / "rk312x_codec.c", 512 * 1024).decode()
        self.assertNotIn("create_freezable_workqueue(", source)
        self.assertNotIn("init_delayed_work", source)
        self.assertIn("msleep(3000);\n\treturn devm_snd_soc_register_component(", source)
        callbacks = self.power_callbacks(source)
        callbacks.append(source[source.index("static int rk312x_playback_path_get("):
                                source.index("static const struct snd_kcontrol_new rk312x_snd_path_controls")])
        for name in ("mid_profile", "quiesce", "reset", "mid_init", "probe", "startup",
                     "suspend", "resume", "remove", "platform_shutdown"):
            start = source.index(" rk312x_" + name + "(")
            callbacks.append(source[source.rindex("\nstatic ", 0, start):source.index("\n}", start) + 2])
        harness = Path(__file__).parent / "kernel/codec_lifecycle_test.c"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "callbacks.inc").write_text("\n".join(callbacks))
            exe = Path(tmp) / "codec-test"
            subprocess.run(["cc", "-std=c11", "-Werror", "-I", tmp, "-I", self.driver,
                            harness, "-o", exe], check=True)
            subprocess.run([exe], check=True)

    @unittest.skipUnless(os.getenv("STOCK_MIXER"), "requires local stock mixer_paths.xml")
    def test_media_routes(self):
        mixer = ET.fromstring(read_local(Path(os.environ["STOCK_MIXER"]), 128 * 1024))
        module = read_local(self.driver / "rk312x_codec.ko", 16 * 1024 * 1024)
        for media, route, control, value in (
            ("speaker", "speaker", "Playback Path", "SPK"),
            ("headphones", "headphones", "Playback Path", "HP_NO_MIC"),
            ("main-mic", "main-mic", "Capture MIC Path", "Main Mic"),
            ("headset-mic", "main-mic", "Capture MIC Path", "Main Mic"),
        ):
            with self.subTest(media=media):
                entry, = mixer.findall(f"./path[@name='media-{media}']")
                target, = entry
                self.assertEqual((target.tag, target.attrib), ("path", {"name": route}))
                leaf, = mixer.findall(f"./path[@name='{route}']")
                ctl, = leaf
                self.assertEqual((ctl.tag, ctl.attrib), ("ctl", {"name": control, "value": value}))
                for label in (control, value):
                    self.assertTrue(label.encode() + b"\0" in module, label)


@unittest.skipUnless(os.getenv("AUDIO_AOSP"), "requires AOSP tinyalsav2 headers")
class PlaybackRouteTest(unittest.TestCase):
    def test_primary_output_transitions(self):
        src = Path(__file__).parent / "android"
        include = Path(os.environ["AUDIO_AOSP"]) / "external/tinyalsa_new/include"
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "route-test"
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-I", include, src / "audio_route_test.cpp", "-o", exe], check=True)
            subprocess.run([exe], check=True)
