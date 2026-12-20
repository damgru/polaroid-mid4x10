"""Non-device tests for the disposable stock init control."""
import os
from pathlib import Path
import stat
import tempfile
from unittest.mock import patch
import unittest

from stock_guest import console_overlay, ext4_overlay, gralloc_overlay, graphics_status, regular, verify


class GuestTests(unittest.TestCase):
    def test_remount_overlay(self):
        line = (b"    mount dummy dummy /data remount nosuid nodev noatime rw "
                b"seclabel,background_gc=on,user_xattr,acl,errors=panic\n")
        rc = b"on post-fs-data\n" + line + b"# background_gc=on, must survive\n"
        self.assertEqual(ext4_overlay(rc), rc.replace(b"background_gc=on,", b"", 1))
        for bad in (b"", rc + line, rc.replace(b"nosuid", b"suid"), ext4_overlay(rc)):
            with self.assertRaises(ValueError):
                ext4_overlay(bad)

    def test_graphics_overlay(self):
        rc = (b"service console /system/bin/sh\n    class core\n    console\n    disabled\n"
              b"    user shell\n    group shell log\n    seclabel u:r:shell:s0\n\n")
        changed = console_overlay(rc)
        self.assertEqual(changed.split(b"\n", 1)[1], rc.split(b"\n", 1)[1])
        self.assertIn(b"exec /system/bin/logcat", changed)
        for bad in (rc + rc, rc.replace(b"user shell", b"user root"), changed):
            with self.assertRaises(ValueError):
                console_overlay(bad)
        prop = b"ro.secure=1\n"
        self.assertEqual(gralloc_overlay(prop), prop + b"\nro.hardware.gralloc=default\n")
        for bad in (b"", prop + prop, gralloc_overlay(prop)):
            with self.assertRaises(ValueError):
                gralloc_overlay(bad)

    def test_graphics_stages(self):
        def row(pid, tag, msg):
            return f"01-01 01:00:02.321 {pid} {pid} I {tag}: {msg}\n"

        def instance(pid, vfb):
            trace = row(pid, "SurfaceFlinger", "SurfaceFlinger is starting")
            trace += row(pid, "libEGL", "loaded /system/lib/egl/libGLES_mali.so")
            trace += row(pid, "libEGL", "eglInitialize(0x1) failed (EGL_BAD_ALLOC)")
            if vfb:
                for field in ("id = Virtual FB", "xres = 1024 px", "yres = 600 px",
                              "xres_virtual = 1024 px", "yres_virtual = 1200 px", "bpp = 32"):
                    trace += row(pid, "gralloc", field)
                trace += row(pid, "SurfaceFlinger", "no suitable EGLConfig found, giving up")
            else:
                trace += row(pid, "SurfaceFlinger",
                             "ERROR: failed to open framebuffer (Operation not permitted), aborting")
            trace += row(pid, "libc", f"Fatal signal 6 (SIGABRT), code -6 in tid {pid} (surfaceflinger)")
            return trace.encode()

        stock = instance(41, False) + instance(42, False)
        graphics_status(stock, "stock")
        prefix = b"fb0: Virtual frame buffer device, using 12288K of video memory\n"
        single = prefix + instance(41, True)
        both = single + instance(42, True)
        graphics_status(both, "vfb")
        for bad in (single, single + instance(41, True), both.replace(b" 41 41 ", b" 41 99 ", 1),
                    both.replace(b"600 px", b"480 px", 1), both.replace(b"32\n", b"16\n"),
                    both.replace(b"Fatal signal 6", b"Fatal signal 7"), stock,
                    both + b"failed to open framebuffer"):
            with self.assertRaises(ValueError):
                graphics_status(bad, "vfb")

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
