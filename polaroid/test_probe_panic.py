"""Trigger a missing-init panic only in a private ARM VM with no storage or network."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from ram.build import archive


def panic_trial(kernel, *, override=False):
    with tempfile.TemporaryDirectory() as tmp:
        initrd = Path(tmp) / "broken.gz"
        # /init exists so the kernel does not try to mount a root disk.
        # Neither the invalid executable nor its fallback can start.
        initrd.write_bytes(archive(b"not an executable"))
        args = "console=ttyAMA0 rdinit=/init init=/missing"
        if override:
            args += " panic=1"
        cmd = ["qemu-system-arm", "-M", "virt", "-cpu", "cortex-a7", "-m", "512", "-nodefaults",
               "-nographic", "-serial", "stdio", "-no-reboot", "-nic", "none",
               "-kernel", kernel, "-initrd", initrd, "-append", args]
        try:
            result = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=16, check=True)
            return result.stdout, False
        except subprocess.TimeoutExpired as exc:
            return exc.stdout or b"", True


class PanicTest(unittest.TestCase):
    def exercise(self, name):
        kernel = Path(os.environ[name]) / "arch/arm/boot/zImage"
        message = b"Kernel panic - not syncing: Requested init /missing failed (error -2)"
        reboot = b"Rebooting in "
        control, running = panic_trial(kernel, override=True)
        self.assertIn(message, control)
        self.assertIn(reboot + b"1 seconds", control)
        self.assertFalse(running)
        report, running = panic_trial(kernel)
        self.assertIn(message, report)
        self.assertNotIn(reboot, report)
        self.assertTrue(running)

    @unittest.skipUnless(os.getenv("SD_ANDROID_BUILD"), "needs the Android SD board kernel")
    def test_android_sd(self):
        from board_sd import check_panic_policy
        check_panic_policy((Path(os.environ["SD_ANDROID_BUILD"]) / "arch/arm/boot/zImage").read_bytes())
        self.exercise("SD_ANDROID_BUILD")

    @unittest.skipUnless(os.getenv("WAIT_USB_BUILD"), "needs the SD wait kernel")
    def test_wait_usb(self):
        self.exercise("WAIT_USB_BUILD")

    @unittest.skipUnless(os.getenv("WAIT_PANEL_BUILD"), "needs the LVDS SD wait kernel")
    def test_wait_panel(self):
        self.exercise("WAIT_PANEL_BUILD")
