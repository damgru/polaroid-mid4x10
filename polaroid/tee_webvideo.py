"""One local VP9 WebView launch after the final DW desktop observation."""
import re

from check_stock import require
from check_webview_probe import PACKAGE, STAMP, video_passed

# Include the buffered user callback. The brief console logger lacks thread
# identities and cannot substantiate the user, action and process sequence.
TRACE = (b"logcat -b events -b system -b main -v threadtime -v uid -v usec "
         b"UserController:I VMcheck:I wm_create_activity:I am_proc_start:I am_crash:I am_anr:I "
         b"MidWebVideo:I MidWebProbe:I MidWebCanvas:I MidWebPixels:I MidVideoDiag:I '*:S' &\n")
START = (b'test "$(getenforce)" = Enforcing && '
         b"log -p i -t VMcheck 'starting web video probe after BOOT_COMPLETED' && "
         b"cmd activity start --user 0 -n org.mid4x10.webprobe/.Probe "
         b"-a org.mid4x10.webprobe.VIDEO || echo MID4X10-video-error\n")
END = re.compile(rb"^MID4X10-window-end\r*\n", re.M)
RESULT = re.compile(STAMP + rb"\S+ +\d+ +\d+ [IEW] MidWebVideo *: (?:PASS|FAIL) [^\n]*\n", re.M)


def check_audio_memory(tail):
    """Reject denied app access to the audioserver control region in this isolated VM."""
    denied = re.search(rb"avc: +denied +\{ [^}]*\bwrite\b[^}]*\}[^\r\n]*"
                       rb" scontext=u:r:untrusted_app:s0[^ ]* tcontext=u:(?:object_r:audioserver_tmpfs:s0"
                       rb" tclass=file|r:audioserver:s0 tclass=memfd_file) permissive=0\b", tail)
    require(not denied, "SELinux denied WebView guest app write to audio shared memory")


class Video:
    def __init__(self, *, window=False, frame=False, http=False, opus=False):
        self.opus = opus
        self.http = http or opus
        self.window = window or frame or self.http
        self.frame = frame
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
        from tee_image import check_system_crash
        check_system_crash(log)
        require(self.offset is not None, "video never requested")
        before, tail = log[:self.offset], log[self.offset:]
        if self.opus:
            check_audio_memory(tail)
        desktop = re.findall(rb"^I/UserController *\( *(\d+)\): Finished processing BOOT_COMPLETED for u0\r*$",
                             before, re.M)
        # The shell prompt can share a line with a buffered boot callback
        # or the probe process start. Preserve all records for sequence,
        # duplicate, component and identity checks in video_passed.
        callback = rb"1000 +(\d+) +\d+ I UserController *: Finished processing BOOT_COMPLETED for u0\r?$"
        launch = (rb"1000 +\d+ +\d+ I am_proc_start *: \[\d+,\d+,\d+," + PACKAGE
                  + rb",[^\r\n]*\]\r?$")
        event = STAMP.removeprefix(b"^") + rb"(?:" + callback + rb"|" + launch + rb")\n"
        tail = re.sub(rb"^console:/ \$ (?=" + event + rb")", b"", tail, flags=re.M)
        replay = re.findall(STAMP + callback, tail, re.M)
        require(len(desktop) == 1 and replay == desktop, "different video boot callback")
        require(not re.search(rb"^MID4X10-video-error\r*$", tail, re.M)
                and video_passed(tail, window=self.window, frame=self.frame, http=self.http, opus=self.opus),
                "missing or failed post-desktop WebView VP9 sequence")


def check_skipped_pulse(log, system):
    """Pair a supplied diagnostic system with evidence through screen enable."""
    from prepare_vm_copy import pulse_properties
    from tee_image import framework_start

    require(system.is_file() and not system.is_symlink(), "expected a private raw system file")
    pulse_properties(system, skipped=True)
    ready = framework_start(log, ams_ready=True)
    launches = list(re.finditer(rb"init: \.\.\. started service 'surfaceflinger' has pid [1-9]\d*\b", log))
    server = re.search(rb"^I/boot_progress_ams_ready\( *([1-9]\d*)\): \d+\r*$", log, re.M)
    screens = list(re.finditer(rb"^I/boot_progress_enable_screen\( *(\d+)\): (\d+)\r*$", log, re.M))
    require(len(launches) == 1 and server and len(screens) == 1 and screens[0][1] == server[1]
            and launches[0].end() < server.start() < screens[0].start() and int(screens[0][2]) >= ready,
            "incomplete startup without animation")
    require(not re.search(rb"init: [^\r\n]*service 'bootanim'|BootAnimation[^\n]*Playing files =", log, re.I),
            "unexpected boot animation activity")


def replay(log, secure, *, window=False, frame=False, http=False, opus=False, usb=False, audio_continuity=False, skip_pulse_system=None):
    """Check a saved DW guest through the video and LVDS presentation."""
    from check_pwm import check_handoff, check_sweep
    from check_sd_health import verify_sd_health
    from monitor_slot import (check_animation, check_lvds_present, check_lvds_renderer, check_usb,
                              check_preload_setting, verify_slot_boot)
    from sd_panel import check_android_panel
    from tee_image import check_system_crash, verify_audio, verify_boot_completed, verify_desktop, verify_early_home

    check_system_crash(log)
    ends = list(END.finditer(log))
    require(len(ends) == 1, "expected one final window boundary")
    verify_slot_boot(log, secure, dw_card=True, usb=usb)
    if usb:
        check_usb(log)
        require(re.search(rb"^MID4X10-usb=adb,running,1\r?\n", log[:ends[0].start()], re.M),
                "USB state reported after desktop observation")
    if audio_continuity:
        verify_audio(log)
        require(b"TimeCheck timeout for IAudio" not in log,
                "audio service timeout during boot or WebView playback")
    check_preload_setting(log, stock=True)
    if skip_pulse_system is None:
        check_animation(log)
    else:
        check_skipped_pulse(log, skip_pulse_system)
    verify_sd_health(log)
    check_android_panel(log, backlight=True)
    check_handoff(log)
    check_sweep(log, require_boot=True)
    check_lvds_renderer(log)
    verify_boot_completed(log, secure)
    verify_early_home(log)
    verify_desktop(log)
    video = Video(window=window, frame=frame, http=http, opus=opus)
    video.offset = ends[0].end()
    video.verify(log)
    check_lvds_present(log)


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    from check_stock import read_local

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-pulse-system", type=Path,
                        help="verify the supplied --vm-skip-pulse system and absence of bootanim activity")
    parser.add_argument("--window", action="store_true", help="require both window PixelCopy results")
    parser.add_argument("--window-opus", action="store_true",
                        help="require HTTP VP9, Opus decoding and active media playback")
    parser.add_argument("--window-http", action="store_true",
                        help="require loopback HTTP 206 delivery, both commits and both window samples")
    parser.add_argument("--window-frame", action="store_true",
                        help="require the video frame callback, both commits and both window samples")
    parser.add_argument("--usb", action="store_true", help="require dummy_hcd enumeration and USB manager state")
    parser.add_argument("--audio-continuity", action="store_true",
                        help="require uninterrupted audio services through the video test")
    parser.add_argument("guest", type=Path)
    parser.add_argument("secure", type=Path)
    args = parser.parse_args()
    guest = read_local(args.guest, 16 << 20)
    replay(guest, read_local(args.secure, 8 << 20), window=args.window, frame=args.window_frame,
           http=args.window_http, opus=args.window_opus, usb=args.usb,
           audio_continuity=args.audio_continuity, skip_pulse_system=args.skip_pulse_system)
    if args.skip_pulse_system is not None:
        print("PASS supplied VM system disables pulse and the log shows no boot animation launch")
    if args.usb:
        print("PASS dummy_hcd enumeration and configured ADB with authorization enabled")
    if args.audio_continuity:
        print("PASS audio services remained up during video playback")
    if re.search(rb"^MID4X10-control-ms=", guest, re.M):
        print("Diagnostic VM with a finalizer timeout override")
    if args.window_frame:
        print("PASS first video frame callback and both window commits")
    if args.window_opus:
        print("PASS unmuted Opus decode and Android media playback callback")
    if args.window_http or args.window_opus:
        print("PASS complete loopback HTTP 206 delivery and both window commits")
    if args.window or args.window_frame or args.window_http or args.window_opus:
        print("PASS first and last VP9 window samples")
    print("PASS DW guest desktop, local VP9 Canvas and no rejected LVDS present observed")
