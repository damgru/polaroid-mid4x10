"""Regression cases for the two Android USB service gates in compiled DEX."""
import unittest
from unittest.mock import Mock

from android.usb.verify_image import MANAGER, SERVER, SERVICE, SIGNATURE, calls, check_calls, check_policy


def block(owner, method, *instructions):
    return [b"  Class descriptor  : '" + owner + b"'",
            b"      name          : '" + method + b"'",
            *(b"  0000: 7110    |0020: " + op + b" // method@0020" for op in instructions)]


def invoke(target):
    return b"invoke-static {v1}, " + target + SIGNATURE


ROWS = (block(SERVER, b"startOtherServices", invoke(SERVICE)) +
        block(SERVICE, b"<init>", invoke(SERVICE)) +
        block(SERVICE, b"hasUdcDevice", invoke(MANAGER)) +
        block(MANAGER, b"hasUdcDevice",
              b'const-string v4, "sys.usb.controller"', b'const-string/jumbo v3, "/sys/class/udc/"',
              b'const-string v2, "/state"', b"invoke-virtual {v1}, Ljava/io/File;.canRead:()Z"))


class UsbFrameworkTest(unittest.TestCase):
    def test_instruction_locations(self):
        found = list(calls(ROWS))
        check_calls(found)
        for i in range(len(found)):
            with self.subTest(i=i), self.assertRaises(ValueError):
                check_calls(found[:i] + found[i + 1:])
        for old, new in ((b"startOtherServices", b"unrelated"), (b"<init>", b"notConstructor"),
                         (b"invoke-static", b"const-string"), (b"/state", b"/status")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                check_calls(list(calls(row.replace(old, new) for row in ROWS)))
        with self.assertRaises(ValueError):
            check_calls(list(calls(ROWS + ROWS)))

    def test_controller_isolation(self):
        fs = Mock()
        fs.read.return_value = b""
        board = (b'(genfscon sysfs "/devices/platform/10180000.usb/udc/10180000.usb/state" '
                 b'(u object_r sysfs_udc ((s0) (s0))))\n')
        guest = board.replace(b"10180000.usb", b"dummy_udc.0")
        fs.contents.return_value = board
        check_policy(fs, "tablet")
        with self.assertRaisesRegex(ValueError, "dummy_udc"):
            check_policy(fs, "vm")
        fs.contents.return_value = board + guest
        check_policy(fs, "vm")
        with self.assertRaisesRegex(ValueError, "VM controller"):
            check_policy(fs, "tablet")
        fs.contents.return_value = board
        fs.read.return_value = b"Inode: 80"
        with self.assertRaisesRegex(ValueError, "Disposable"):
            check_policy(fs, "tablet")
        fs.contents.return_value = board.replace(b"/platform", b"")
        with self.assertRaisesRegex(ValueError, "10180000"):
            check_policy(fs, "tablet")
