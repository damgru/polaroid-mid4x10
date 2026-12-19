"""Regression cases for the VKMS Android console checkpoint."""
import unittest

from check_graphics_boot import check_graphics_boot


LOG = b"""Kernel command line: console=ttyAMA0
[drm] Initialized vkms 1.0.0 for vkms on minor 0
init: Loading SELinux policy
init: ... started service 'vendor.graphics.allocator' has pid 368
init: ... started service 'vendor.hwcomposer-3' has pid 370
init: ... started service 'surfaceflinger' has pid 380
servicemanager: Caller(pid=370,uid=1000,sid=u:r:hal_graphics_composer_default:s0) Found android.hardware.graphics.composer3.IComposer/default in device VINTF manifest.
servicemanager: Caller(pid=368,uid=1000,sid=u:r:hal_graphics_allocator_default:s0) Found android.hardware.graphics.allocator.IAllocator/default in device VINTF manifest.
"""


class GraphicsBootTest(unittest.TestCase):
    def test_vintf_lookups(self):
        check_graphics_boot(LOG.replace(b"\n", b"\r\n"))

    def test_wrong_service_or_environment(self):
        for token in (b"Initialized vkms", b"Loading SELinux", b"Caller(pid=370", b"uid=1000",
                      b"allocator_default", b"IComposer/default", b"IAllocator/default",
                      b"surfaceflinger", b"pid 368"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                check_graphics_boot(LOG.replace(token, b"wrong"))

    def test_denial_restart_or_multiple_boots(self):
        for event in (b"avc:  denied { read write }", b"permissive=1", b"Kernel panic",
                      b"init: Service 'vendor.graphics.allocator' (pid 368) exited with status 1",
                      b"init: Sending SIGKILL to service 'surfaceflinger' (pid 380) process group...",
                      b"init: ... started service 'vendor.hwcomposer-3' has pid 412", LOG):
            with self.subTest(event=event), self.assertRaises(ValueError):
                check_graphics_boot(LOG + event)
