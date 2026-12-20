"""Non-device tests for the disposable stock init control."""
import os
from pathlib import Path
import stat
import tempfile
from unittest.mock import patch
import unittest

from stock_guest import ext4_overlay, regular, verify


class GuestTests(unittest.TestCase):
    def test_remount_overlay(self):
        line = (b"    mount dummy dummy /data remount nosuid nodev noatime rw "
                b"seclabel,background_gc=on,user_xattr,acl,errors=panic\n")
        rc = b"on post-fs-data\n" + line + b"# background_gc=on, must survive\n"
        self.assertEqual(ext4_overlay(rc), rc.replace(b"background_gc=on,", b"", 1))
        for bad in (b"", rc + line, rc.replace(b"nosuid", b"suid"), ext4_overlay(rc)):
            with self.assertRaises(ValueError):
                ext4_overlay(bad)

    def test_regular_only(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            tmp = Path(directory)
            plain = tmp / "plain"
            plain.write_bytes(b"abc")
            (tmp / "link").symlink_to(plain)
            (tmp / "dirlink").symlink_to(tmp)
            os.mkfifo(tmp / "pipe")
            for bad in (tmp, tmp / "link", tmp / "dirlink" / "plain",
                        tmp / "pipe", Path("relative"), tmp / ".." / tmp.name / "plain"):
                with self.subTest(path=bad), self.assertRaises((ValueError, OSError)):
                    with regular(bad, 4096):
                        self.fail("unsafe input")
            with regular(plain, 3, True) as stream:
                self.assertFalse(stream.writable())
                self.assertEqual(stream.read(), b"abc")
            with self.assertRaises(ValueError):
                with regular(plain, 2):
                    self.fail("oversized input")

    def test_block_rejected_before_io(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            simulated = Path(directory) / "device"
            simulated.touch()
            with patch("stock_guest.os.fstat") as status, patch("builtins.open") as io:
                status.return_value.st_mode = stat.S_IFBLK
                with self.assertRaisesRegex(ValueError, "regular file"):
                    with regular(simulated, 4096):
                        self.fail("unexpected read")
                io.assert_not_called()

    @unittest.skipUnless(os.getenv("STOCK_GUEST_TRACE"), "private stock guest trace")
    def test_log(self):
        with regular(os.environ["STOCK_GUEST_TRACE"], 4 << 20) as stream:
            log = stream.read()
        verify(log)
        with self.assertRaises(ValueError):
            verify(log, remount=True)
        fixed = b"EXT4-fs (vdd): re-mounted. Opts: user_xattr,acl,errors=panic"
        corrected = b"\n".join(fixed if b"Unrecognized mount option" in line else line
                               for line in log.splitlines())
        verify(corrected, remount=True)
        with self.assertRaises(ValueError):
            verify(corrected.replace(b"errors=panic", b"errors=continue"), remount=True)
        for marker in (b"permissive=0", b"SELinux:  Starting in enforcing mode", b"healthd",
                       b"target=/data", b"target=/metadata", b"target=/system", b"target=/cache"):
            with self.assertRaises(ValueError):
                verify(log.replace(marker, b"missing"))
        for suffix in (b"Kernel panic", b"permissive=1", log):
            with self.assertRaises(ValueError):
                verify(log + suffix)
