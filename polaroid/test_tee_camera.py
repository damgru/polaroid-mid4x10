"""Camera2 evidence checks independent of Android wall clock speed."""
from io import BytesIO
from itertools import permutations
from pathlib import Path
import unittest
from unittest.mock import patch

from qemu_early import early
from tee_camera import Camera, check_frames, check_session, check_suite

OPEN = (b'I/CameraService(  400): CameraService::connect call (PID 442 "org.mid4x10.camera2probe", '
        b'camera ID 1) and Camera API version 2\r\n')
CLOSE = b"I/CameraService(  400): disconnect: Disconnected client for camera 1 for PID 442\r\n"


def connected(log):
    return log.replace(b"OPEN front\r\n", b"OPEN front\r\n" + OPEN)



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
        log = connected(report())
        self.assertFalse(camera.observe(start + log, stream))
        # A partial PID at the edge of a serial read can still grow.
        self.assertFalse(camera.observe(start + log + CLOSE.rstrip(), stream))
        self.assertFalse(camera.observe(start + log + CLOSE.replace(b"442", b"443"), stream))
        self.assertTrue(camera.observe(start + log + CLOSE, stream))
        self.assertIn(b"CameraService:I", stream.getvalue())
        check_session(log + CLOSE)
        with self.assertRaises(ValueError):
            camera.verify(start + report())

    @patch("tee_image.verify_desktop")
    def test_jpeg_requires_one_matching_result_and_decoded_photo(self, desktop):
        camera = Camera(jpeg=True)
        stream = BytesIO()
        start = b"MID4X10-window-end\r\n"
        self.assertFalse(camera.observe(start, stream))
        self.assertIn(b"camera2_probe.bin jpeg &&", stream.getvalue())
        prefix = [b"START front 640x480 JPEG", b"DEVICES count=1", b"OPEN front",
                  b"CONFIGURE 640x480", b"STILL quality=90"]
        frame = b"RESULT frame=0 timestamp=91 quality=90"
        image = b"JPEG bytes=13025 timestamp=91 decoded=640x480"
        for pair in ([frame, image], [image, frame]):
            messages = prefix + pair + [b"PASS front 640x480 JPEG frames=1 quality=90"]
            log = b"MID4X10-camera2-pid=442\r\n" + b"".join(
                b"I/MidCamera2Probe(  442): " + msg + b"\r\n" for msg in messages)
            self.assertFalse(camera.observe(start + log, stream))
            self.assertTrue(camera.observe(start + connected(log) + CLOSE, stream))
            check_session(connected(log) + CLOSE, jpeg=True)
            check_frames(log, jpeg=True)
            with self.assertRaises(ValueError):
                check_frames(log)
            for before, after in ((b"13025", b"524281"), (b"13025", b"3"), (b"91 decoded", b"92 decoded"),
                                  (b"640x480", b"639x480"), (b"90", b"91"), (frame, image)):
                with self.subTest(before=before), self.assertRaises(ValueError):
                    check_frames(log.replace(before, after), jpeg=True)
        with self.assertRaisesRegex(ValueError, "JPEG requires"):
            early(Path("unused"), dw_camera_jpeg=True)

    @patch("tee_image.verify_desktop")
    def test_paired_outputs_require_one_sensor_time_and_support(self, desktop):
        camera = Camera(paired=True)
        stream = BytesIO()
        start = b"MID4X10-window-end\r\n"
        self.assertFalse(camera.observe(start, stream))
        self.assertIn(b"camera2_probe.bin paired &&", stream.getvalue())
        prefix = [b"START front 640x480 YUV_420_888+JPEG", b"DEVICES count=1", b"OPEN front",
                  b"CONFIGURE 640x480 supported=true", b"STILL quality=90"]
        events = [b"RESULT frame=0 timestamp=91 quality=90", b"JPEG bytes=13025 timestamp=91 decoded=640x480",
                  b"IMAGE bytes=460800 timestamp=91 slot=0"]
        for order in permutations(events):
            messages = prefix + list(order) + [b"PASS front 640x480 YUV_420_888+JPEG frames=1 quality=90"]
            log = connected(b"MID4X10-camera2-pid=442\r\n" + b"".join(
                b"I/MidCamera2Probe(  442): " + msg + b"\r\n" for msg in messages)) + CLOSE
            check_session(log, paired=True)
            for before, after in ((b"91 decoded", b"90 decoded"), (b"91 slot", b"92 slot"),
                                  (b"slot=0", b"slot=2"), (b" supported=true", b""),
                                  (events[1], events[2]), (b"460800", b"460799")):
                with self.assertRaises(ValueError):
                    check_session(log.replace(before, after), paired=True)
        for kwargs in (dict(jpeg=True), dict(suite=True), dict(repeat=True)):
            with self.assertRaises(ValueError):
                Camera(paired=True, **kwargs)
        with self.assertRaisesRegex(ValueError, "paired capture requires"):
            early(Path("unused"), dw_camera_paired=True)

    def test_reject_bad_camera_shutdown_after_success(self):
        log = connected(report())
        for error in (b"E/MidCameraHAL(  356): Unsupported camera configuration",
                      b"E/Camera3-Device(  400): Camera 1: configureStreamsLocked: not supported",
                      b"E/CameraDeviceClient(  400): endConfigureLocked: Unsupported outputs",
                      b"MID4X10-camera2-error"):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, "service or shell"):
                check_session(log + error + b"\r\n" + CLOSE)
        for bad in (log, report() + CLOSE, CLOSE + log, log + CLOSE * 2,
                    log + CLOSE.replace(b"400", b"401"), log + CLOSE.replace(b"442", b"443"),
                    log.replace(b"camera ID 1", b"camera ID 0") + CLOSE,
                    log.replace(b"camera2probe", b"other") + CLOSE):
            with self.assertRaises(ValueError):
                check_session(bad)

    @patch("tee_image.verify_desktop")
    def test_repeating_session_drains_images_after_last_result(self, desktop):
        camera = Camera(repeat=True)
        stream = BytesIO()
        start = b"MID4X10-window-end\r\n"
        self.assertFalse(camera.observe(start, stream))
        self.assertIn(b"camera2_probe.bin repeat &&", stream.getvalue())
        prefix = report().split(b"BURST 2")[0] + b"REPEAT minimum=8\r\n"

        def line(msg):
            return b"I/MidCamera2Probe(  442): " + msg + b"\r\n"

        log = connected(prefix)
        for i in range(9):
            log += line(b"RESULT frame=%d timestamp=%d" % (i, i + 100))
            if i == 8:
                log += line(b"SEQUENCE last=8")
            log += line(b"IMAGE bytes=460800 timestamp=%d slot=%d" % (i + 100, i % 2))
            if i == 7:
                log += line(b"STOP")
        log += line(b"PASS front 640x480 YUV_420_888 repeating=9")
        self.assertFalse(camera.observe(start + log, stream))
        self.assertTrue(camera.observe(start + log + CLOSE, stream))
        check_session(log + CLOSE, repeat=True)
        with self.assertRaisesRegex(ValueError, "invalid Camera2 stop"):
            check_session(log.replace(b"slot=0", b"slot=1", 4) + CLOSE, repeat=True)
        for before, after in ((b"last=8", b"last=7"), (b"slot=1", b"slot=0"),
                              (b"repeating=9", b"repeating=8"), (b"108 slot", b"107 slot"),
                              (b"frame=8", b"frame=7"), (line(b"STOP"), b""),
                              (line(b"SEQUENCE last=8"), b""), (line(b"STOP"), line(b"STOP") * 2)):
            with self.subTest(before=before), self.assertRaises(ValueError):
                check_session(log.replace(before, after) + CLOSE, repeat=True)
        with self.assertRaises(ValueError):
            check_session(log + CLOSE)
        with self.assertRaises(ValueError):
            check_session(connected(report()) + CLOSE, repeat=True)
        for args in ({}, dict(dw_camera2=(Path("provider"), Path("app")), dw_camera_jpeg=True)):
            with self.assertRaisesRegex(ValueError, "repeating preview"):
                early(Path("unused"), dw_camera_repeat=True, **args)

    @patch("tee_image.verify_desktop")
    def test_window_samples_follow_first_image_of_each_slot(self, desktop):
        with self.assertRaisesRegex(ValueError, "requires repeating"):
            Camera(window=True)
        with self.assertRaisesRegex(ValueError, "requires repeating"):
            check_frames(report(), window=True)
        stream = BytesIO()
        with self.assertRaisesRegex(ValueError, "requires --dw-camera-repeat"):
            early(Path("unused"), dw_camera_window=True)
        camera = Camera(repeat=True, window=True)
        self.assertFalse(camera.observe(b"MID4X10-window-end\r\n", stream))
        self.assertIn(b"camera2_probe.bin window &&", stream.getvalue())

        def line(msg):
            return b"I/MidCamera2Probe(  442): " + msg + b"\r\n"

        prefix = connected(report().split(b"BURST 2")[0]) + b"REPEAT minimum=8\r\n"
        frames = [line(b"IMAGE bytes=460800 timestamp=%d slot=%d" % (100 + i, slot)) +
                  line(b"RESULT frame=%d timestamp=%d" % (i, 100 + i))
                  for i, slot in enumerate((1, 1, 0, 0, 1, 0, 1, 0))]
        first = line(b"WINDOW pixels=307200 timestamp=100 slot=1")
        second = line(b"WINDOW pixels=307200 timestamp=102 slot=0")
        stop = line(b"STOP") + line(b"SEQUENCE last=7")
        end = line(b"PASS front 640x480 YUV_420_888 repeating=8") + CLOSE
        body = b"".join(frames) + stop
        for valid in (frames[0] + first + b"".join(frames[1:]) + stop + second, body + first + second):
            check_session(prefix + valid + end, repeat=True, window=True)
            with self.assertRaises(ValueError):
                check_session(prefix + valid + end, repeat=True)
        for invalid in (body, body + first, body + first * 2 + second, body + second + first,
                        first + body + second, frames[0] + first + second + b"".join(frames[1:]) + stop,
                        body + first.replace(b"100", b"101") + second,
                        body + first + second.replace(b"102", b"103"),
                        body + first + second.replace(b"slot=0", b"slot=1"),
                        body + first.replace(b"307200", b"307199") + second):
            with self.assertRaises(ValueError):
                check_session(prefix + invalid + end, repeat=True, window=True)

    @patch("tee_image.verify_desktop")
    def test_three_modes_share_one_service(self, desktop):
        def mode(name, pid, messages):
            log = b"MID4X10-camera2-pid=442\r\n" + b"".join(
                b"I/MidCamera2Probe(  442): " + msg + b"\r\n" for msg in messages)
            return (b"MID4X10-camera2-mode=" + name + b"\r\n" +
                    (connected(log) + CLOSE).replace(b"442", pid))

        common = [b"DEVICES count=1", b"OPEN front", b"CONFIGURE 640x480"]
        first = b"MID4X10-camera2-mode=burst\r\n" + connected(report()) + CLOSE
        second = mode(b"jpeg", b"450", [b"START front 640x480 JPEG", *common, b"STILL quality=90",
                      b"RESULT frame=0 timestamp=91 quality=90", b"JPEG bytes=13025 timestamp=91 decoded=640x480",
                      b"PASS front 640x480 JPEG frames=1 quality=90"])
        repeated = [b"START front 640x480 YUV_420_888", *common, b"REPEAT minimum=8"]
        for i in range(8):
            repeated.extend([b"RESULT frame=%d timestamp=%d" % (i, i + 1),
                             b"IMAGE bytes=460800 timestamp=%d slot=%d" % (i + 1, i % 2)])
        third = mode(b"repeat", b"480", repeated + [b"STOP", b"SEQUENCE last=7",
                     b"PASS front 640x480 YUV_420_888 repeating=8"])
        end = b"MID4X10-camera2-suite-end\r\n"
        suite = first + second + third + end
        check_suite(suite)
        gap = b"E/MidCameraHAL( 401): delayed shutdown failure\r\n"
        with self.assertRaisesRegex(ValueError, "camera error"):
            check_suite(first + second.replace(b"I/MidCamera2Probe", gap + b"I/MidCamera2Probe", 1) + third + end)
        queried = suite.replace(b"CONFIGURE 640x480", b"CONFIGURE 640x480 supported=true")
        check_suite(queried, query=True)
        paired = mode(b"paired", b"501", [b"START front 640x480 YUV_420_888+JPEG", *common,
                      b"STILL quality=90", b"RESULT frame=0 timestamp=91 quality=90",
                      b"IMAGE bytes=460800 timestamp=91 slot=0", b"JPEG bytes=13025 timestamp=91 decoded=640x480",
                      b"PASS front 640x480 YUV_420_888+JPEG frames=1 quality=90"])
        window = mode(b"window", b"502", repeated + [b"STOP", b"SEQUENCE last=7",
                      b"WINDOW pixels=307200 timestamp=1 slot=0", b"WINDOW pixels=307200 timestamp=2 slot=1",
                      b"PASS front 640x480 YUV_420_888 repeating=8"])
        batch = (first + second + third + paired + window + end).replace(
            b"CONFIGURE 640x480", b"CONFIGURE 640x480 supported=true")
        check_suite(batch, all_modes=True)
        late = b"I/MidCamera2Probe( 480): IMAGE bytes=460800 timestamp=9 slot=0\r\n"
        marker = b"MID4X10-camera2-mode=paired\r\n"
        with self.assertRaisesRegex(ValueError, "paired .*unexpected Camera2 process"):
            check_suite(batch.replace(marker, marker + late), all_modes=True)
        for bad in (queried, batch.replace(b"502", b"501"), batch.replace(b"307200", b"307199"),
                    batch.replace(b"supported=true", b"supported=false", 1),
                    batch.replace(b"timestamp=91 slot=0", b"timestamp=92 slot=0")):
            with self.assertRaises(ValueError):
                check_suite(bad, all_modes=True)
        with self.assertRaises(ValueError):
            check_suite(batch, query=True)
        with self.assertRaises(ValueError):
            Camera(all_modes=True, jpeg=True)
        with self.assertRaises(ValueError):
            early(Path("unused"), dw_camera_all=True)
        stream = BytesIO()
        self.assertFalse(Camera(all_modes=True).observe(b"MID4X10-window-end\r\n", stream))
        self.assertIn(b"camera2_probe.bin suite-all ", stream.getvalue())
        for incomplete in (suite, queried.replace(b" supported=true", b"", 1),
                           queried.replace(b"supported=true", b"supported=false")):
            with self.assertRaises(ValueError):
                check_suite(incomplete, query=True)
        with self.assertRaisesRegex(ValueError, "requires"):
            early(Path("unused"), dw_camera_query=True)
        with self.assertRaisesRegex(ValueError, "requires"):
            Camera(query=True)
        commands = BytesIO()
        self.assertFalse(Camera(suite=True, query=True).observe(b"MID4X10-window-end\r\n", commands))
        self.assertIn(b"camera2_probe.bin suite-query ", commands.getvalue())
        for bad in (first + third + end, suite.replace(b"480):", b"450):"), suite.replace(b"450", b"442"),
                    first + second.replace(b"400", b"401") + third + end, suite + end,
                    first + second + third, third + first + second + end, suite + b"MID4X10-camera2-error\n"):
            with self.assertRaises(ValueError):
                check_suite(bad)
        camera = Camera(suite=True)
        stream = BytesIO()
        start = b"MID4X10-window-end\r\n"
        for partial in (b"", first, first + second, first + second + third):
            self.assertFalse(camera.observe(start + partial, stream))
        failed = second.replace(b"PASS front 640x480 JPEG frames=1 quality=90", b"FAIL request 0")
        self.assertFalse(camera.observe(start + first + failed, stream))
        self.assertTrue(camera.observe(start + first + failed + third + end, stream))
        with self.assertRaisesRegex(ValueError, "jpeg .*FAIL request 0"):
            check_suite(first + failed + third + end)
        with self.assertRaisesRegex(ValueError, "jpeg .*repeat"):
            check_suite(first + failed + third.replace(b"PASS front", b"FAIL front") + end)
        before_open = first + second.split(b"OPEN front")[0] + b"FAIL private-data\r\n"
        self.assertTrue(camera.observe(start + before_open, stream))
        rejected = second.split(b"CONFIGURE ")[0] + b"FAIL open rejected\r\n"
        self.assertIn(b"connect call", rejected)
        self.assertTrue(camera.observe(start + first + rejected, stream))
        with self.assertRaisesRegex(ValueError, "jpeg .*app reported failure") as result:
            check_suite(before_open)
        self.assertNotIn("private-data", str(result.exception))
        self.assertTrue(camera.observe(start + suite, stream))
        self.assertEqual(stream.getvalue().count(b"camera2_probe.bin suite"), 1)
        with self.assertRaises(ValueError):
            Camera(suite=True, jpeg=True)
        with self.assertRaisesRegex(ValueError, "Camera2 suite"):
            early(Path("unused"), dw_camera_suite=True, dw_camera_repeat=True)

    def test_require_dedicated_desktop(self):
        for args in ({}, dict(dw_early_home=True, dw_desktop=Path("test"), dw_lvds=True, dw_web_video=True)):
            with self.assertRaisesRegex(ValueError, "Camera2"):
                early(Path("unused"), dw_camera2=(Path("provider"), Path("app")), **args)
