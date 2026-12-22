"""Protect the board's USB identities, FunctionFS mode and device-only role."""
import os
from pathlib import Path
import re
import subprocess
import unittest
from xml.etree import ElementTree

from check_radio import cells
from ram.sd_card import BOARD
from ram.system_disk import verify_usb


MODES = {"adb": "0006", "mtp": "0001", "mtp,adb": "0011", "ptp": "0002", "ptp,adb": "0012"}
RC = (BOARD / "mid4x10-usb.rc").read_text()


class UsbTest(unittest.TestCase):
    def test_udc_monitor(self):
        make = (BOARD / "polaroid_mid4x10.mk").read_text()
        self.assertIn("DEVICE_PACKAGE_OVERLAYS += device/polaroid/mid4x10/overlay", make)
        config = ElementTree.parse(BOARD / "overlay/frameworks/base/core/res/res/values/config.xml")
        self.assertEqual(config.findtext("bool[@name='config_enableUdcSysfsUsbStateUpdate']"), "true")
        contexts = (BOARD / "sepolicy/vendor/genfs_contexts").read_text().splitlines()
        self.assertIn("genfscon sysfs /devices/platform/10180000.usb/udc/10180000.usb/state "
                      "u:object_r:sysfs_udc:s0", contexts)

        virtual = (BOARD / "sepolicy/vm/genfs_contexts").read_text().splitlines()
        self.assertIn("genfscon sysfs /devices/platform/dummy_udc.0/udc/dummy_udc.0/state "
                      "u:object_r:sysfs_udc:s0", virtual)
        self.assertFalse(any("dummy_udc" in line for line in contexts))

    def test_deferred_adbd(self):
        # The request and the queued event must both check the current
        # configuration. A switch to none or MTP may occur between them.
        blocks = RC.split("\non ")[1:]
        event = "mid4x10-start-adbd"
        requests = [block.splitlines()[0] for block in blocks
                    if f"    trigger {event}" in block.splitlines()]
        starts = [block.splitlines()[0] for block in blocks
                  if "    start adbd" in block.splitlines()]
        modes = [f"property:sys.usb.config={mode} && property:sys.usb.configfs=2"
                 for mode in MODES if "adb" in mode.split(",")]
        self.assertCountEqual(requests, modes)
        self.assertCountEqual(starts, [f"{event} && {mode}" for mode in modes])

    def test_adbd_bind_wait(self):
        prop = "sys.usb.adb.disabled"
        context = (BOARD / "sepolicy/system_ext/property_contexts").read_text()
        self.assertIn(f"{prop} u:object_r:ffs_config_prop:s0 exact bool", context.splitlines())
        self.assertNotIn("vendor.sys.usb.adb.disabled", RC)
        pause = f"    setprop {prop} 1"
        release = f"    setprop {prop} 0"
        self.assertEqual(RC.count(pause), 2)
        self.assertEqual(RC.count(release), 3)
        blocks = RC.split("\non ")[1:]
        initial, reset = blocks[:2]
        self.assertTrue(initial.startswith("init\n"))
        self.assertLess(initial.index(pause), initial.index("setprop sys.usb.configfs 2"))
        self.assertTrue(reset.startswith("property:sys.usb.config=none "))
        self.assertLess(reset.index("stop adbd"), reset.index(pause))
        self.assertLess(reset.index(pause), reset.index("setprop sys.usb.state none"))
        for mode in MODES:
            block, = [b for b in blocks if b.startswith(f"property:sys.usb.config={mode} ")
                      and "UDC ${sys.usb.controller}" in b]
            if "adb" in mode.split(","):
                self.assertLess(block.index("UDC ${sys.usb.controller}"), block.index(release))
                self.assertLess(block.index(release), block.index(f"setprop sys.usb.state {mode}"))
            else:
                self.assertNotIn(prop, block)

    def test_functionfs(self):
        self.assertIn("mid4x10-usb.rc:$(TARGET_COPY_OUT_SYSTEM)/etc/init/mid4x10-usb.rc",
                      (BOARD / "polaroid_mid4x10.mk").read_text())
        self.assertIn("write /config/usb_gadget/g1/idVendor 0x2207", RC)
        self.assertIn("setprop sys.usb.configfs 2", RC)
        self.assertNotIn("persist.sys.usb", RC)
        self.assertNotIn("ro.adb.secure", RC)
        self.assertIn(r"write /config/usb_gadget/g1/UDC \n" + "\n", RC)
        for fn in ("adb", "mtp", "ptp"):
            self.assertIn(f"mount functionfs {fn} /dev/usb-ffs/{fn} nodev noexec nosuid", RC)
        blocks = RC.split("\non ")[1:]
        bindings = [block for block in blocks if "UDC ${sys.usb.controller}" in block]
        self.assertEqual(len(bindings), len(MODES))
        for mode, pid in MODES.items():
            action, = [b for b in bindings if b.startswith(f"property:sys.usb.config={mode} ")]
            trigger, commands = action.split("\n", 1)
            self.assertIn("property:sys.usb.configfs=2", trigger)
            self.assertIn("property:sys.usb.controller=*", trigger)
            self.assertEqual("property:sys.usb.ffs.ready=1" in trigger, "adb" in mode)
            self.assertIn(f"idProduct 0x{pid}", commands)
            links = re.findall(r"functions/ffs\.(\w+) /config/usb_gadget/g1/configs/b\.1/f(\d)", commands)
            self.assertEqual(links, [(fn, str(i)) for i, fn in enumerate(mode.split(","), 1)])
            self.assertLess(commands.index("symlink"), commands.index("UDC"))
            self.assertTrue(commands.strip().endswith("setprop sys.usb.state " + mode))

    @unittest.skipUnless(os.getenv("STOCK_CPIO"), "requires private boot cpio")
    def test_legacy_modes(self):
        with Path(os.environ["STOCK_CPIO"]).open("rb") as archive:
            stock = subprocess.check_output(["cpio", "-i", "--to-stdout", "init.rk30board.usb.rc"],
                                            stdin=archive, stderr=subprocess.PIPE, text=True)
        for mode, pid in MODES.items():
            section = stock.split("on property:sys.usb.config=" + mode + "\n")[1].split("\non ")[0]
            self.assertIn("android0/idVendor 2207", section)
            self.assertIn("android0/idProduct " + pid, section)

    @unittest.skipUnless(os.getenv("USB_DTB") and os.getenv("STOCK_DTB"), "requires both trees")
    def test_dwc2(self):
        node = "/usb@10180000"
        stock, tree = (Path(os.environ[name]) for name in ("STOCK_DTB", "USB_DTB"))
        for key in ("reg", "interrupts"):
            self.assertEqual(cells(stock, node, key), cells(tree, node, key))
        for key, value in (("dr_mode", b"peripheral"), ("status", b"okay")):
            self.assertEqual(subprocess.check_output(["fdtget", tree, node, key]).strip(), value)

    def test_reject_incomplete_mounts(self):
        marker = b"MID4X10-usb-configfs=2"
        success = b"Service 'exec 1 (/system/bin/mid4x10-usb-test)' (pid 57) exited with status 0 waiting\n"
        verify_usb(success + marker)
        for log in (b"", marker, marker + success, success.replace(b"status 0", b"status 21") + marker,
                    b"mid4x10-usb.rc:8 failed\n" + success + marker):
            with self.assertRaises(ValueError):
                verify_usb(log)
