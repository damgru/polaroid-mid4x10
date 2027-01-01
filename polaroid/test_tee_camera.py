"""Camera2 evidence checks independent of Android wall clock speed."""
from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import patch

from qemu_early import early
from tee_camera import Camera, check_frames


def report():
    messages = [b"START front 640x480 YUV_420_888", b"DEVICES count=1", b"OPEN front",
                b"CONFIGURE 640x480", b"BURST 2", b"RESULT frame=0 timestamp=100",
                b"IMAGE bytes=460800 timestamp=100", b"IMAGE bytes=460800 timestamp=200",
                b"RESULT frame=1 timestamp=200", b"PASS front 640x480 YUV_420_888 frames=2"]
    return b"MID4X10-camera2-pid=442\r\n" + b"".join(
        b"I/MidCamera2Probe(  442): " + msg + b"\r\n" for msg in messages)


class CameraTest(unittest.TestCase):
    def test_require_two_matching_frames_from_one_app(self):
        log = report()
        check_frames(log)
        for old, new in ((b"pid=442", b"pid=441"), (b"442): IMAGE", b"443): IMAGE"),
                         (b"frame=1", b"frame=0"), (b"timestamp=200", b"timestamp=100"),
                         (b"frame=1 timestamp=200", b"frame=1 timestamp=201"),
                         (b"460800", b"460799"), (b"PASS", b"FAIL"), (b"count=1", b"count=0")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                check_frames(log.replace(old, new))
        with self.assertRaises(ValueError):
            check_frames(log + log)

    @patch("tee_image.verify_desktop")
    def test_launch_once_after_launcher_and_ignore_old_pass(self, desktop):
        camera = Camera()
        stream = BytesIO()
        self.assertTrue(camera.observe(b"Kernel panic", stream))
        desktop.assert_not_called()
        start = report() + b"MID4X10-window-end\r\n"
        self.assertFalse(camera.observe(start, stream))
        self.assertFalse(camera.observe(start, stream))
        desktop.assert_called_once_with(start)
        self.assertEqual(stream.getvalue().count(b"camera2_probe.bin"), 1)
        self.assertTrue(camera.observe(start + report(), stream))
        with self.assertRaises(ValueError):
            camera.verify(start + report())

    def test_require_dedicated_desktop(self):
        for args in ({}, dict(dw_early_home=True, dw_desktop=Path("test"), dw_lvds=True, dw_web_video=True)):
            with self.assertRaisesRegex(ValueError, "Camera2"):
                early(Path("unused"), dw_camera2=(Path("provider"), Path("app")), **args)
