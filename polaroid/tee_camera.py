"""Camera2 burst after the disposable DW guest has reached the launcher."""
import re

from check_stock import require

PID = re.compile(rb"^MID4X10-camera2-pid=([1-9][0-9]*)\r*$", re.M)
MESSAGE = re.compile(rb"^I/MidCamera2Probe *\( *(\d+)\): ([^\r\n]+)\r*$", re.M)
PASS = b"PASS front 640x480 YUV_420_888 frames=2"


JPEG_PASS = b"PASS front 640x480 JPEG frames=1 quality=90"


def check_frames(log, *, jpeg=False):
    pids = PID.findall(log)
    require(len(pids) == 1, "expected one Camera2 client")
    lines = MESSAGE.findall(log)
    require(lines and all(pid == pids[0] for pid, _ in lines), "unexpected Camera2 process")
    events = [msg for _, msg in lines]
    if jpeg:
        require(events[:5] == [b"START front 640x480 JPEG", b"DEVICES count=1", b"OPEN front",
                               b"CONFIGURE 640x480", b"STILL quality=90"] and
                len(events) == 8 and events[-1] == JPEG_PASS, "incomplete Camera2 JPEG")
        image, result = sorted(events[5:7])
        frame = re.fullmatch(rb"RESULT frame=\d+ timestamp=([1-9]\d*) quality=90", result)
        photo = re.fullmatch(rb"JPEG bytes=([1-9]\d*) timestamp=([1-9]\d*) decoded=640x480", image)
        require(frame and photo and frame[1] == photo[2] and 4 <= int(photo[1]) <= 524288 - 8,
                "invalid Camera2 JPEG")
        return
    require(events[:5] == [b"START front 640x480 YUV_420_888", b"DEVICES count=1", b"OPEN front",
                           b"CONFIGURE 640x480", b"BURST 2"] and len(events) == 10 and events[-1] == PASS,
            "incomplete Camera2 preview")
    results, images = [], []
    for msg in events[5:-1]:
        result = re.fullmatch(rb"RESULT frame=(\d+) timestamp=([1-9]\d*)", msg)
        if result:
            results.append(tuple(map(int, result.groups())))
        else:
            image = re.fullmatch(rb"IMAGE bytes=460800 timestamp=([1-9]\d*)", msg)
            require(image, "invalid Camera2 image")
            images.append(int(image[1]))
    require(len(results) == 2 and results[0][0] < results[1][0] and
            [time for _, time in results] == images and images[0] < images[1], "Camera2 timestamp mismatch")


class Camera:
    def __init__(self, *, jpeg=False):
        self.offset = None
        self.jpeg = jpeg
        self.success = JPEG_PASS if jpeg else PASS

    def observe(self, log, stream):
        if self.offset is None:
            if not re.search(rb"^MID4X10-window-end\r*\n", log, re.M):
                return True
            from tee_image import verify_desktop
            verify_desktop(log)
            self.offset = len(log)
            mode = b" jpeg" if self.jpeg else b""
            stream.write(b"sh /system/etc/camera2_probe.bin" + mode + b" && "
                         b"logcat -v brief -s MidCamera2Probe:I || echo MID4X10-camera2-error\n")
            stream.flush()
            return False
        tail = log[self.offset:]
        return bool(any(msg == self.success or msg.startswith(b"FAIL ") for _, msg in MESSAGE.findall(tail))
                    or re.search(rb"^MID4X10-camera2-error\r*$", tail, re.M)
                    or b"Kernel panic" in tail or b"FATAL EXCEPTION" in tail)

    def verify(self, log):
        from tee_image import check_system_crash
        check_system_crash(log)
        require(self.offset is not None, "Camera2 never requested")
        for marker in (b"GC0329 CIF vb2 queue verified", b"policy capability memfd_class=1",
                       b"sid=u:r:hal_camera_default:s0) Found android.hardware.camera.provider.ICameraProvider/internal/0",
                       b"sid=u:r:cameraserver:s0) Found android.frameworks.cameraservice.service.ICameraService/default"):
            require(marker in log[:self.offset], "missing camera boot evidence " + marker.decode())
        require(not re.search(rb"avc: +denied.*scontext=u:r:(?:hal_camera_default|cameraserver):", log),
                "camera SELinux denial")
        check_frames(log[self.offset:], jpeg=self.jpeg)
