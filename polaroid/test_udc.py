"""Static DWC2 and Rockchip USB PHY checks, with optional private inputs."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from check_udc import PHY, PORT, REQUIRED, USB, kernel, tree, settings, contexts
from ram.sd_card import BOARD


class PhysicalUdc(unittest.TestCase):
    def test_controller_name(self):
        policy = (BOARD / "sepolicy/vendor/genfs_contexts").read_text()
        name = "10180000.usb"
        self.assertEqual(contexts(name, policy), "/devices/platform/10180000.usb/udc/10180000.usb/state")
        legacy = policy.replace("/devices/platform/", "/devices/")
        for text in (legacy, legacy + policy, policy.replace("sysfs_udc", "sysfs")):
            with self.assertRaises(ValueError):
                contexts(name, text)

    def test_builtin(self):
        config = "".join(f"CONFIG_{name}=y\n" for name in REQUIRED)
        settings(config + "CONFIG_USB_DUMMY_HCD=m\n")
        for extra in ("USB_DUMMY_HCD=y", "USB_G_SERIAL=y"):
            with self.assertRaises(ValueError):
                settings(config + "CONFIG_" + extra)
        for driver in ("USB_DWC2", "PHY_ROCKCHIP_INNO_USB2", "USB_F_FS"):
            with self.assertRaises(ValueError):
                settings(config.replace(driver + "=y", driver + "=m"))

    @unittest.skipUnless(os.getenv("EARLY_QEMU_BUILD"), "requires board kernel")
    def test_kernel(self):
        kernel(Path(os.environ["EARLY_QEMU_BUILD"]))

    @unittest.skipUnless(os.getenv("USB_DTB") and os.getenv("STOCK_DTB"), "requires both trees")
    def test_device_trees(self):
        board, stock = (Path(os.environ[name]) for name in ("USB_DTB", "STOCK_DTB"))
        self.assertEqual(tree(board, stock), "10180000.usb")
        for node, key, kind, value in (
            (USB, "dr_mode", "s", "host"), (USB, "phys", "x", "0"),
            (USB, "mask", "x", "1"), (USB, "interrupt-parent", "x", "0"),
            (PHY, "status", "s", "disabled"), (PHY, "assigned-clock-parents", "x", "0"),
            (PORT, "interrupts", "x", "0 23 4 0 34 4 0 33 4"),
            (PORT, "interrupt-names", "s", "otg-id otg-bvalid linestate"),
            ("/syscon@20008000", "status", "s", "disabled"),
        ):
            with self.subTest(node=node, key=key), tempfile.TemporaryDirectory() as work:
                tmp = Path(work) / "test.dtb"
                shutil.copyfile(board, tmp)
                subprocess.run(["fdtput", "-t", kind, tmp, node, key, *value.split()], check=True)
                with self.assertRaises(ValueError):
                    tree(tmp, stock)
