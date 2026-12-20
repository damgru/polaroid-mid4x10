"""One private QEMU gesture after Android has drawn the OP-TEE desktop."""
import json
import re
import socket

from check_stock import require
from check_touch_probe import fixture, passed

PROFILE = b"mid4x10: firmware profile 0x3670, axes 800x480, 4884 writes"
TRACE = (b"logcat -b events -b system -b main -v threadtime -v uid -v usec "
         b"UserController:I VMcheck:I am_proc_start:I am_crash:I am_anr:I MidTouchProbe:I '*:S' &\n")
START = (b"test \"$(getenforce)\" = Enforcing && "
         b"log -t VMcheck 'starting touch probe after BOOT_COMPLETED' && "
         b"cmd activity start --user 0 -n org.mid4x10.touchprobe/.Probe || echo MID4X10-touch-error\n")


# READY can precede the end of the window transition. Sample the same
# focused input window twice. The app still rejects obscured events.
FOCUS = (b"echo MID4X10-focus-start; "
         b"for n in 1 2; do if [ $n = 2 ]; then sleep 8; fi; "
         b"dumpsys -t 25 input | grep -A1 '^  FocusedWindows:$'; "
         b"done; echo MID4X10-focus-end\n")
WINDOW = (rb"^  FocusedWindows:\r?\n    displayId=0, name='([0-9a-f]+) "
          rb"org\.mid4x10\.touchprobe/org\.mid4x10\.touchprobe\.Probe'\r?$")


def gesture(path):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(4)
        client.connect(str(path))
        with client.makefile("rb") as stream:
            require("QMP" in json.loads(stream.readline()), "missing QMP greeting")
            keys = [{"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": "f12"}}}
                    for down in (True, False)]
            for command in ({"execute": "qmp_capabilities"},
                            {"execute": "input-send-event", "arguments": {"events": keys}}):
                client.sendall(json.dumps(command).encode() + b"\n")
                for _ in range(32):
                    reply = json.loads(stream.readline())
                    if "event" not in reply:
                        require("return" in reply, "QMP touch command failed")
                        break
                else:
                    raise ValueError("no QMP response")


class Touch:
    trace = TRACE

    def __init__(self, path, check_desktop, *, resume=False, fault=False):
        self.fault = fault
        self.resume = resume
        self.path = path
        self.check_desktop = check_desktop
        self.started = self.checking = self.sent = False

    def observe(self, log, shell):
        if not self.started:
            if not re.search(rb"^MID4X10-window-end\r*$", log, re.M):
                return False
            self.check_desktop(log)
            require(fixture(log, ready=True, resume=self.resume, fault=self.fault)
                    and log.count(PROFILE) == 1, "wrong virtual touch profile")
            shell.write(START)
            shell.flush()
            self.started = True
        if re.search(rb"^MID4X10-touch-error\r*$|MidTouchProbe *: FAIL ", log, re.M):
            raise ValueError("guest touch activity failed")
        if not self.sent and passed(log, log, ready=True, resume=self.resume, fault=self.fault):
            if not self.checking:
                shell.write(FOCUS)
                shell.flush()
                self.checking = True
                return False
            if not re.search(rb"^MID4X10-focus-end\r?$", log, re.M):
                return False
            samples = re.findall(rb"^MID4X10-focus-start\r?\n(.*?)^MID4X10-focus-end\r?$",
                                 log, re.M | re.S)
            windows = re.findall(WINDOW, samples[0], re.M) if len(samples) == 1 else []
            require(len(windows) == 2 and windows[0] == windows[1], "unstable touch window")
            gesture(self.path)
            self.sent = True
        return self.complete(log)

    def complete(self, log):
        return self.sent and passed(log, log, resume=self.resume, fault=self.fault)
