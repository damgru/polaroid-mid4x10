"""Non-device tests for the disposable stock init control."""
import os
from pathlib import Path
import stat
import tempfile
from unittest.mock import patch
import unittest

from stock_guest import regular, verify


class GuestTests(unittest.TestCase):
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
        for marker in (b"permissive=0", b"SELinux:  Starting in enforcing mode", b"healthd",
                       b"target=/data", b"target=/metadata", b"target=/system", b"target=/cache"):
            with self.assertRaises(ValueError):
                verify(log.replace(marker, b"missing"))
        for suffix in (b"Kernel panic", b"permissive=1", log):
            with self.assertRaises(ValueError):
                verify(log + suffix)
