"""Camera2 capture after the disposable DW guest has reached the launcher."""
import re

from check_stock import require

PID = re.compile(rb"^MID4X10-camera2-pid=([1-9][0-9]*)\r*$", re.M)
MESSAGE = re.compile(rb"^I/MidCamera2Probe *\( *(\d+)\): ([^\r\n]+)\r*$", re.M)
PASS = b"PASS front 640x480 YUV_420_888 frames=2"
CONNECTED = re.compile(
    rb'^I/CameraService *\( *(\d+)\): CameraService::connect call '
    rb'\(PID (\d+) "org\.mid4x10\.camera2probe", camera ID 1\) and Camera API version 2\r*$', re.M)
DISCONNECTED = re.compile(
    rb"^I/CameraService *\( *(\d+)\): disconnect: Disconnected client for camera 1 for PID (\d+)\r*\n", re.M)
CAMERA_ERROR = re.compile(
    rb"^[EF]/(?:MidCameraHAL|Camera3-Device|Camera3-OutputStream|CameraDeviceClient|CameraService|AndroidRuntime)"
    rb" *\( *\d+\): ", re.M)
SHELL_ERROR = re.compile(rb"^MID4X10-camera2-error\r*$", re.M)


def check_frames(log, *, jpeg=False, repeat=False, query=False, paired=False, window=False):
    require(not window or repeat, "Camera2 window requires repeating preview")
    require(sum((jpeg, repeat, paired)) <= 1, "conflicting Camera2 modes")
    pids = PID.findall(log)
    require(len(pids) == 1, "expected one Camera2 client")
    lines = MESSAGE.findall(log)
    require(lines and all(pid == pids[0] for pid, _ in lines), "unexpected Camera2 process")
    events = [msg for _, msg in lines]
    config = b"CONFIGURE 640x480 supported=true" if query or paired else b"CONFIGURE 640x480"
    if jpeg or paired:
        fmt = b"YUV_420_888+JPEG" if paired else b"JPEG"
        passed = b"PASS front 640x480 " + fmt + b" frames=1 quality=90"
        require(events[:5] == [b"START front 640x480 " + fmt, b"DEVICES count=1", b"OPEN front",
                               config, b"STILL quality=90"] and
                len(events) == 8 + int(paired) and events[-1] == passed, "incomplete Camera2 JPEG")
        *preview, image, result = sorted(events[5:-1])
        frame = re.fullmatch(rb"RESULT frame=\d+ timestamp=([1-9]\d*) quality=90", result)
        photo = re.fullmatch(rb"JPEG bytes=([1-9]\d*) timestamp=([1-9]\d*) decoded=640x480", image)
        require(frame and photo and frame[1] == photo[2] and 4 <= int(photo[1]) <= 524288 - 8,
                "invalid Camera2 JPEG")
        if paired:
            yuv = re.fullmatch(rb"IMAGE bytes=460800 timestamp=([1-9]\d*) slot=[01]", preview[0])
            require(yuv and yuv[1] == frame[1], "invalid paired Camera2 preview")
        return
    require(events[:5] == [b"START front 640x480 YUV_420_888", b"DEVICES count=1", b"OPEN front",
                           config, b"REPEAT minimum=8" if repeat else b"BURST 2"],
            "incomplete Camera2 preview")
    results, images, slots = [], [], set()
    pending_windows = []
    stopped = ended = False
    for msg in events[5:-1]:
        result = re.fullmatch(rb"RESULT frame=(\d+) timestamp=([1-9]\d*)", msg)
        if result:
            require(not ended, "result after Camera2 sequence completion")
            results.append(tuple(map(int, result.groups())))
        elif window and msg.startswith(b"WINDOW "):
            require(pending_windows and msg == pending_windows.pop(0), "unexpected Camera2 window sample")
        elif repeat and msg == b"STOP":
            require(not stopped and len(slots) == 2 and min(len(results), len(images)) >= 8,
                    "invalid Camera2 stop")
            stopped = True
        elif repeat and msg.startswith(b"SEQUENCE "):
            require(stopped and not ended and msg == b"SEQUENCE last=%d" % results[-1][0],
                    "invalid Camera2 sequence completion")
            ended = True
        else:
            pattern = rb"IMAGE bytes=460800 timestamp=([1-9]\d*)" + (rb" slot=([01])" if repeat else b"")
            image = re.fullmatch(pattern, msg)
            require(image, "invalid Camera2 image")
            images.append(int(image[1]))
            if repeat:
                # PixelCopy callbacks may trail sequence completion. Expect
                # only the first image from each DMA slot, in capture order.
                if window and image[2] not in slots:
                    pending_windows.append(b"WINDOW pixels=307200 timestamp=%s slot=%s" % image.groups())
                slots.add(image[2])
    if repeat:
        require(not pending_windows, "missing Camera2 window sample")
        require(ended and 8 <= len(images) <= 64 and
                events[-1] == b"PASS front 640x480 YUV_420_888 repeating=%d" % len(images),
                "incomplete Camera2 repeating preview")
    else:
        require(len(images) == 2 and events[-1] == PASS, "incomplete Camera2 burst")
    require([time for _, time in results] == images and
            all(a[0] < b[0] and a[1] < b[1] for a, b in zip(results, results[1:])),
            "Camera2 timestamp mismatch")


def check_session(log, *, jpeg=False, repeat=False, query=False, paired=False, window=False):
    check_frames(log, jpeg=jpeg, repeat=repeat, query=query, paired=paired, window=window)
    events = list(MESSAGE.finditer(log))
    require(not SHELL_ERROR.search(log) and not CAMERA_ERROR.search(log, events[0].start()),
            "Camera2 service or shell error")
    pid = PID.search(log)[1]
    opened = list(CONNECTED.finditer(log))
    closed = list(DISCONNECTED.finditer(log))
    require(len(opened) == len(closed) == 1 and opened[0][2] == pid and
            opened[0].groups() == closed[0].groups(), "expected one matching Camera2 connection and disconnect")
    require(events[2].end() < opened[0].start() < events[3].start() and events[-1].end() < closed[0].start(),
            "unexpected Camera2 connection order")


MODE = re.compile(rb"^MID4X10-camera2-mode=([^\r\n]+)\r*\n", re.M)
SUITE_END = re.compile(rb"^MID4X10-camera2-suite-end\r*\n", re.M)


def check_suite(log, *, query=False, all_modes=False):
    starts = list(MODE.finditer(log))
    ends = list(SUITE_END.finditer(log))
    modes = [b"burst", b"jpeg", b"repeat"]
    if all_modes:
        modes.extend([b"paired", b"window"])
    require([m[1] for m in starts] == modes[:len(starts)] and len(ends) <= 1,
            "unexpected Camera2 suite order")
    services = set()
    failures = []
    boundaries = [m.start() for m in starts[1:]]
    boundaries.append(ends[0].start() if ends else len(log))
    for start, end in zip(starts, boundaries):
        part = log[start.end():end]
        mode = start[1].decode("ascii")
        try:
            # Report a fixed diagnostic instead of echoing arbitrary guest exception text.
            for _, msg in MESSAGE.findall(part):
                if msg.startswith(b"FAIL "):
                    if re.fullmatch(rb"FAIL request [0-9]{1,3}", msg):
                        raise ValueError(msg.decode("ascii"))
                    raise ValueError("app reported failure")
            require(not CAMERA_ERROR.search(part), "camera error during suite")
            check_session(part, jpeg=mode == "jpeg", repeat=mode in ("repeat", "window"),
                          query=query or all_modes, paired=mode == "paired", window=mode == "window")
            services.add(CONNECTED.search(part)[1])
        except ValueError as error:
            failures.append(f"{mode} ({error})")
    require(not failures, "Camera2 failures in " + ", ".join(failures))
    require(len(starts) == len(modes) and ends and starts[-1].end() < ends[0].start() and not SHELL_ERROR.search(log),
            "incomplete Camera2 suite")
    clients = PID.findall(log)
    require(len(set(clients)) == len(clients) == len(modes), "expected distinct Camera2 clients")
    require(len(services) == 1, "CameraService restarted between launches")


class Camera:
    def __init__(self, *, jpeg=False, repeat=False, suite=False, query=False, paired=False, window=False, all_modes=False):
        self.offset = None
        self.all_modes = all_modes
        suite = suite or all_modes
        require(not query or suite, "Camera2 query requires suite")
        require(not window or repeat, "Camera2 window requires repeating preview")
        self.window = window
        self.query = query
        self.suite = suite
        require(sum((jpeg, repeat, suite, paired)) <= 1, "conflicting Camera2 modes")
        self.paired = paired
        self.jpeg = jpeg
        self.repeat = repeat

    def observe(self, log, stream):
        if self.offset is None:
            if not re.search(rb"^MID4X10-window-end\r*\n", log, re.M):
                return True
            from tee_image import verify_desktop
            verify_desktop(log)
            self.offset = len(log)
            if self.suite:
                mode = b"suite-all" if self.all_modes else b"suite-query" if self.query else b"suite"
                stream.write(b"sh /system/etc/camera2_probe.bin " + mode + b" || echo MID4X10-camera2-error\n")
                stream.flush()
                return False
            mode = (b" window" if self.window else b" repeat" if self.repeat else
                    b" paired" if self.paired else b" jpeg" if self.jpeg else b"")
            stream.write(b"sh /system/etc/camera2_probe.bin" + mode + b" && "
                         b"logcat -v brief -s MidCamera2Probe:I CameraService:I MidCameraHAL:E "
                         b"CameraDeviceClient:E Camera3-Device:E Camera3-OutputStream:E AndroidRuntime:E "
                         b"|| echo MID4X10-camera2-error\n")
            stream.flush()
            return False
        tail = log[self.offset:]
        # The activity logs PASS before closing its session. Camera3 can
        # still fail while removing the final output, so wait for disconnect.
        if SHELL_ERROR.search(tail) or b"Kernel panic" in tail or b"FATAL EXCEPTION" in tail:
            return True
        failed = {pid for pid, msg in MESSAGE.findall(tail) if msg.startswith(b"FAIL ")}
        if self.suite:
            # The guest waits for disconnect before launching the next case.
            # Keep collecting after a failed capture, but do not wait for
            # a disconnect that cannot happen if the app failed before open.
            configured = {pid for pid, msg in MESSAGE.findall(tail) if msg.startswith(b"CONFIGURE ")}
            return bool(failed - configured or SUITE_END.search(tail))
        if failed:
            return True
        pid = PID.search(tail)
        return bool(pid and any(client == pid[1] for _, client in DISCONNECTED.findall(tail)))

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
        if self.suite:
            check_suite(log[self.offset:], query=self.query, all_modes=self.all_modes)
        else:
            check_session(log[self.offset:], jpeg=self.jpeg, repeat=self.repeat, paired=self.paired,
                          window=self.window)
