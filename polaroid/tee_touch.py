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

    def __init__(self, path, check_desktop, *, resume=False):
        self.resume = resume
        self.path = path
        self.check_desktop = check_desktop
        self.started = self.sent = False

    def observe(self, log, shell):
        if not self.started:
            if not re.search(rb"^MID4X10-window-end\r*$", log, re.M):
                return False
            self.check_desktop(log)
            require(fixture(log, ready=True, resume=self.resume) and log.count(PROFILE) == 1, "wrong virtual touch profile")
            shell.write(START)
            shell.flush()
            self.started = True
        if re.search(rb"^MID4X10-touch-error\r*$|MidTouchProbe *: FAIL ", log, re.M):
            raise ValueError("guest touch activity failed")
        if not self.sent and passed(log, log, ready=True, resume=self.resume):
            gesture(self.path)
            self.sent = True
        return self.complete(log)

    def complete(self, log):
        return self.sent and passed(log, log, resume=self.resume)
