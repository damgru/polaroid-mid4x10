"""Private slot test boundaries and optional board boot evidence."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from unittest.mock import patch

from monitor_slot import prepare, radio_modules, verify_slot_boot
from qemu_early import early, virt_psci_tree
from ram.rockchip_boot import verify_handoff


class SlotTest(unittest.TestCase):
    def test_radio_requires_monitor(self):
        with self.assertRaisesRegex(ValueError, "requires --qemu-monitor"):
            early(Path("."), qemu_radio=Path("."))

    @unittest.skipUnless(os.getenv("RADIO_PRIVATE") and os.getenv("RADIO_KERNEL"), "requires radio staging")
    def test_radio_metadata(self):
        build, folder = (Path(os.environ[key]) for key in ("RADIO_KERNEL", "RADIO_PRIVATE"))
        entries = radio_modules(build, folder)
        path, mode, data = next(e for e in entries if e[0].endswith("/r8723bs.ko"))
        for old, new, error in ((b"dB723", b"d0000", "SDIO alias"),
                                (b"vermagic=", b"invalidx=", "wrong ARM"),
                                (b"\x7fELF", b"XXXX", "wrong ARM")):
            with self.subTest(error=error), patch("monitor_slot.system_disk.input_modules",
                    return_value=[(path, mode, data.replace(old, new))]), self.assertRaisesRegex(ValueError, error):
                radio_modules(build, folder)

    def test_require_private_monitor_profile(self):
        options = dict(trust_gap=True, loader_args="android", stock_slot=["boot", "recovery", "parm"],
                       product=Path("."), qemu_monitor=["work", "aosp", "hal"])
        for bad in (dict(trust_gap=False), dict(loader_args="stock"), dict(stock_slot=None),
                    dict(product=None), dict(qemu_dual=True), dict(qemu_rng=Path(".")),
                    dict(tablet_system=Path(".")), dict(synthetic_sd=True), dict(qemu_vkms=Path("."))):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "single-core"):
                early(Path("."), **(options | bad))

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires private SD kernel tree")
    def test_temporary_monitor_devices(self):
        src = Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb"
        original = src.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "sd.dtb"
            shutil.copyfile(src, tree)
            virt_psci_tree(tree, single=True)
            args = prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=4")
            self.assertIn("console=ttyAMA0,115200n8", args.split())
            self.assertIn("maxcpus=1", args.split())

            def get(option, *keys):
                return subprocess.check_output(["fdtget", option, tree, *keys], text=True).strip()

            self.assertEqual(get("-l", "/cpus"), "cpu@0")
            self.assertEqual(get("-tu", "/cpus/cpu@0", "reg"), "0")
            self.assertNotIn("psci", get("-l", "/").split())
            self.assertEqual(get("-ts", "/firmware/optee", "method"), "smc")
            self.assertEqual(get("-tx", "/uart@9000000", "reg"), "9000000 1000")
            for node in ("/mmc@10214000", "/i2c@2005a000"):
                self.assertEqual(get("-ts", node, "status"), "disabled")
            board = "polaroid,midb147pce51 rockchip,rk3126"
            self.assertEqual(get("-ts", "/", "compatible"), board)
            shutil.copyfile(src, tree)
            virt_psci_tree(tree, single=True)
            prepare(tree, "console=ttyGS0 rdinit=/init maxcpus=4", radio=True)
            self.assertEqual(get("-ts", "/", "compatible"), board + " linux,dummy-virt")
        self.assertEqual(src.read_bytes(), original)

    @unittest.skipUnless(os.getenv("TEE_SLOT_LOGS"), "requires private SD monitor boot logs")
    def test_slot_log(self):
        logs = Path(os.environ["TEE_SLOT_LOGS"])
        normal = (logs / "normal.log").read_bytes()
        secure = (logs / "secure.log").read_bytes()

        def validate(log):
            verify_handoff(log, split=True, ram_base=0x60000000, logo=True)
            verify_slot_boot(log, secure)

        validate(normal)
        for marker in (b"9dbfffff", b"9fc00000", b"69400000", b"nomap non-reusable",
                       b"Load bootconfig:", b"init: Boot device", b"mmcblk0: mmc0:",
                       b"mmcblk0p2", b"mmcblk0p4", b"target=/data,", b"init second stage started!"):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                validate(normal.replace(marker, b"missing"))
        with self.assertRaises(ValueError):
            validate(normal + b"WARNING: bad device tree")
