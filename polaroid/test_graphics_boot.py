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

    def test_changing_frames_after_surfaceflinger_lookup(self):
        lookup = (b"servicemanager: Caller(pid=380,uid=1000,sid=u:r:surfaceflinger:s0) Found "
                  b"android.hardware.graphics.composer3.IComposer/default in device VINTF manifest.\n")
        first = b"[ 255.012345] MID4X10 VKMS 1024x600 planes=1 varied=1 crc=1234abcd\r\n"
        second = first.replace(b"1234abcd", b"6789fedc")
        check_graphics_boot(LOG + lookup + first + second, frames=True)
        start = b"init: ... started service 'bootanim' has pid 550\n"
        end = b"init: Service 'bootanim' (pid 550) exited with status 0 oneshot service took 30 seconds\n"
        prefix = LOG + lookup + start + first + second
        third = first.replace(b"1234abcd", b"33aa4455")
        check_graphics_boot(prefix + end + third, after_bootanim=True)
        for tail in (end + second, end + third.replace(b"varied=1", b"varied=0"),
                     third + end, end + start + third, end.replace(b"550", b"551") + third,
                     end.replace(b"status 0", b"status 1") + third):
            with self.subTest(tail=tail), self.assertRaises(ValueError):
                check_graphics_boot(prefix + tail, after_bootanim=True)
        for sample in (first, second.replace(b"varied=1", b"varied=0"),
                       second.replace(b"planes=1", b"planes=0"), second.replace(b"600", b"768"),
                       second.replace(b"6789fedc", b"6789fedc0")):
            with self.subTest(sample=sample), self.assertRaisesRegex(ValueError, "checksums"):
                check_graphics_boot(LOG + lookup + first + sample, frames=True)
        for data in (LOG + first + second + lookup, LOG + lookup.replace(b"380", b"384") + first + second,
                     LOG + lookup + first + second + b"avc:  denied"):
            with self.assertRaises(ValueError):
                check_graphics_boot(data, frames=True)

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
