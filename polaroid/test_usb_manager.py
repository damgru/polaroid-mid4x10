"""Reject partial Android USB snapshots even when dumpsys exits successfully."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from check_usb_manager import EXPECTED, check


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
