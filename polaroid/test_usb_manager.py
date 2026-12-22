"""Reject partial Android USB snapshots even when dumpsys exits successfully."""
import hashlib
import os
import re
from pathlib import Path
import tempfile
import unittest

from check_usb_manager import EXPECTED, check, check_bind


REPORT = b"""USB MANAGER STATE (dumpsys usb):
{
  device_manager={
    handler={
      current_functions_applied=true
      connected=true
      configured=true
    }
  }
}
"""
PROPS = b"".join(k + b"=" + v + b"\n" for k, v in EXPECTED.items())


class UsbManagerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.save("usb")
        self.save("usb.after")

    def save(self, name, report=REPORT, props=PROPS, err=b"", rc=b"0\n"):
        manifest = []
        for ext, data in zip(("", ".props", ".err", ".rc"), (report, props, err, rc)):
            (self.root / (name + ext)).write_bytes(data)
            manifest.append(f"{hashlib.sha256(data).hexdigest()}  {name}{ext}\n")
        (self.root / (name + ".sha256")).write_text("".join(manifest))

    @unittest.skipUnless(os.getenv("USB_NO_UDC_LOG") and os.getenv("USB_DUMMY_LOG"),
                         "needs early DW serial logs without and with dummy_hcd")
    def test_wait_for_controller(self):
        for host, key in enumerate(("USB_NO_UDC_LOG", "USB_DUMMY_LOG")):
            with self.subTest(key=key):
                log = Path(os.environ[key]).read_bytes()
                stamps = list(re.finditer(rb"^\[ *([0-9]+\.[0-9]+)\] ", log, re.M))
                first = next((m for m in stamps if log.startswith(b"read descriptors", m.end())), None)
                self.assertIsNotNone(first, "missing initial FunctionFS descriptors")
                end = next((m for m in stamps if float(m[1]) >= float(first[1]) + 60), None)
                self.assertIsNotNone(end, "incomplete first minute after descriptor setup")
                early = log[:end.start()]
                self.assertEqual(early.count(b"init: starting service 'adbd'..."), 1)
                self.assertIn(b"init: ... started service 'adbd' has pid", early[:first.start()])
                self.assertNotIn(b"init: Service 'adbd' (pid ", early)
                self.assertNotIn(b"Kernel panic", early)
                self.assertNotRegex(early, rb"mid4x10-usb.rc:[^\n]*failed")
                self.assertEqual(re.findall(rb"\] read (descriptors|strings)\r*$", early, re.M),
                                 [b"descriptors", b"strings"])
                if host:
                    check_bind(early)
                else:
                    self.assertNotIn(b"dummy_hcd", early)
                    self.assertNotIn(b"sys.usb.controller=*", early)
                    self.assertNotIn(b"setprop sys.usb.adb.disabled 0", early)

    def test_cold_bind(self):
        mode = b"sys.usb.config=adb && sys.usb.configfs=2"

        def action(trigger):
            return b"init: processing action (" + trigger + b") from (/system/etc/init/mid4x10-usb.rc:41)\r\n"

        daemon = b"init: starting service 'adbd'...\r\n"
        deferred = action(mode + b" && mid4x10-start-adbd")
        start = action(mode) + daemon + deferred
        bind = action(mode + b" && sys.usb.controller=* && sys.usb.ffs.ready=1")
        host = b"usb 1-1: new high-speed USB device number 2 using dummy_hcd\r\n"
        fail = b"init: Command (/system/etc/init/mid4x10-usb.rc:44) failed: Device or resource busy\n"
        check_bind(start + bind + host)
        from monitor_slot import check_usb
        pre = b"Loaded kernel module /lib/modules/dummy_hcd.ko\ninit: Switching root\n"
        descriptors = b"[  21.00] read descriptors\n[  21.01] read strings\n"
        state = (b"MID4X10-usb-start\r\n      current_functions_applied=true\r\n"
                 b"      connected=true\r\n      configured=true\r\nMID4X10-usb=adb,running,1\r\n")
        complete = pre + start + descriptors + bind + host + state
        check_usb(complete)
        media = b"[  31.00] read descriptors\n[  31.01] bcdVersion must be 0x0100\n[  31.02] read strings\n"
        pms = b"I/boot_progress_pms_ready(  497): 273393\n"
        ams = b"I/boot_progress_ams_ready(  497): 341621\n"
        check_usb(complete.replace(host, host + pms + media * 2 + ams))
        for extra in (media * 2, pms + media + ams, pms + media * 3 + ams,
                      pms + descriptors * 2 + ams, pms + ams + media * 2,
                      pms + media.replace(b"bcdVersion must be", b"bcdVersion must be] bcdVersion must be") * 2 + ams):
            with self.assertRaises(ValueError):
                check_usb(complete.replace(host, host + extra))
        for bad in (complete + descriptors, complete.replace(pre, b""), complete.replace(state, b""),
                    pre + start + descriptors + bind + state + host, pre + descriptors + start + bind + host + state,
                    complete.replace(b"configured=true", b"configured=false"),
                    complete.replace(b"connected=true", b"connected=true\n      connected=true"),
                    complete.replace(b"current_functions_applied=true", b""), complete.replace(b"running,1", b"running,0"),
                    complete + b"init: Service 'adbd' (pid 111) received SIGKILL", complete + state):
            with self.assertRaises(ValueError):
                check_usb(bad)
        check_bind(action(mode) + deferred + daemon + bind + host)
        for log in (start + daemon + bind + host, action(mode) + deferred + bind + host,
                    start + bind, bind + host, start + bind * 2 + host,
                    start + host + bind, start + bind + host * 2,
                    start + bind + fail + host, start + bind + host + fail,
                    start + bind + host + b"couldn't find an available UDC"):
            with self.subTest(log=log), self.assertRaises(ValueError):
                check_bind(log)

    def test_pair(self):
        check(self.root)
        (self.root / "usb.after").unlink()
        with self.assertRaises(ValueError):
            check(self.root)

    def test_incomplete(self):
        for case in (dict(report=b"", err=b"Can't find service: usb\n"), dict(err=b"warning"),
                     dict(rc=b"1\n"), dict(report=REPORT + b"DUMP TIMEOUT"),
                     dict(report=REPORT.replace(b"device_manager", b"host_manager")),
                     dict(report=REPORT.replace(b"connected=true", b"host_connected=true")),
                     dict(report=REPORT.replace(b"configured=true", b"configured=false")),
                     dict(report=REPORT.replace(b"applied=true", b"applied=false")),
                     dict(props=PROPS.replace(b"configfs=2", b"configfs=1")),
                     dict(props=PROPS.replace(b"adb.secure=1", b"adb.secure=0")),
                     dict(props=PROPS + b"sys.usb.state=none\n")):
            self.save("usb.after", **case)
            with self.subTest(case=case), self.assertRaises(ValueError):
                check(self.root)

    def test_corrupt_or_redirected(self):
        path = self.root / "usb.rc"
        path.write_bytes(b"2\n")
        with self.assertRaisesRegex(ValueError, "digest"):
            check(self.root)
        path.unlink()
        path.symlink_to("usb.after.rc")
        with self.assertRaisesRegex(ValueError, "Invalid"):
            check(self.root)
