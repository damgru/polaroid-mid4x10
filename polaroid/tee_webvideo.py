"""One local VP9 WebView launch after the final DW desktop observation."""
import re

from check_stock import require
from check_webview_probe import STAMP, video_passed

# Include the buffered user callback. The brief console logger lacks thread
# identities and cannot substantiate the user, action and process sequence.
TRACE = (b"logcat -b events -b system -b main -v threadtime -v uid -v usec "
         b"UserController:I VMcheck:I wm_create_activity:I am_proc_start:I am_crash:I am_anr:I "
         b"MidWebVideo:I MidWebProbe:I MidWebCanvas:I MidWebPixels:I '*:S' &\n")
START = (b'test "$(getenforce)" = Enforcing && '
         b"log -p i -t VMcheck 'starting web video probe after BOOT_COMPLETED' && "
         b"cmd activity start --user 0 -n org.mid4x10.webprobe/.Probe "
         b"-a org.mid4x10.webprobe.VIDEO || echo MID4X10-video-error\n")
END = re.compile(rb"^MID4X10-window-end\r*\n", re.M)
RESULT = re.compile(STAMP + rb"\S+ +\d+ +\d+ [IEW] MidWebVideo *: (?:PASS|FAIL) [^\n]*\n", re.M)


class Video:
    def __init__(self):
        self.offset = None

    def observe(self, log, stream):
        """Called only when the desktop runner would otherwise stop."""
        if self.offset is None:
            if not END.search(log):
                return True  # Preserve earlier failures and timeouts.
            from tee_image import verify_desktop
            verify_desktop(log)
            self.offset = len(log)
            stream.write(TRACE + START)
            stream.flush()
            return False
        tail = log[self.offset:]
        return bool(RESULT.search(tail) or re.search(rb"^MID4X10-video-error\r*\n", tail, re.M)
                    or b"Kernel panic" in tail or b"FATAL EXCEPTION" in tail
                    or b"init: Service 'zygote' (pid " in tail
                    or b"init: Service 'surfaceflinger' (pid " in tail)

    def verify(self, log):
        require(self.offset is not None, "video never requested")
        before, tail = log[:self.offset], log[self.offset:]
        desktop = re.findall(rb"^I/UserController *\( *(\d+)\): Finished processing BOOT_COMPLETED for u0\r*$",
                             before, re.M)
        replay = re.findall(STAMP + rb"1000 +(\d+) +\d+ I UserController *: Finished processing BOOT_COMPLETED for u0\r?$",
                            tail, re.M)
        require(len(desktop) == 1 and replay == desktop, "different video boot callback")
        require(not re.search(rb"^MID4X10-video-error\r*$", tail, re.M) and video_passed(tail),
                "missing or failed post-desktop WebView VP9 sequence")
