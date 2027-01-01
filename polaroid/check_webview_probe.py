#!/usr/bin/env python3
"""Check one QEMU WebView run from private uid/threadtime logcat files, oldest first."""
import argparse
from pathlib import Path
import re

from check_stock import read_local


STAMP = rb"^\d\d-\d\d \d\d:\d\d:\d\d\.\d+ +"
PACKAGE = rb"org\.mid4x10\.webprobe"
EXPECTED = [b"START", b"PROVIDER com.android.webview", b"DOM_OK", b"PASS DOM_PIXELCOPY"]
VIDEO_EXPECTED = [b"START", b"PROVIDER com.android.webview", b"VP9_READY", b"FRAME_FIRST",
                  b"TIME_ADVANCED", b"FRAME_LAST", b"ENDED", b"PASS VP9_WEBM_CANVAS"]


WINDOW_EXPECTED = [
    *VIDEO_EXPECTED[:4], b"WINDOW_FIRST", *VIDEO_EXPECTED[4:-1],
    b"WINDOW_LAST", b"PASS VP9_WEBM_WINDOW",
]
REPEAT_EXPECTED = [
    *VIDEO_EXPECTED[:2], b"DOCUMENT 1", *VIDEO_EXPECTED[2:-1],
    b"CLOSED 1", b"REOPEN 2", VIDEO_EXPECTED[1], b"DOCUMENT 2", *VIDEO_EXPECTED[2:-1],
    b"PASS VP9_WEBM_CANVAS_REPEAT",
]


def video_passed(log, *, repeat=False, window=False, software=False, frame=False, http=False, opus=False, peer=False,
                 peer_play_first=False):
    """Require one boot, one explicit VIDEO Activity launch and one main thread."""
    opus = opus or peer
    http = http or opus
    window = window or software or frame or http
    if repeat and window:
        return False
    # A diagnostic Canvas can replace the video element only in the
    # separate control APK. Its observations never prove playback.
    if re.search(STAMP + rb"\S+ +\d+ +\d+ I MidWebPixels *: control=", log, re.M):
        return False
    system = STAMP + rb"1000 +([1-9]\d*) +[1-9]\d* I "
    boots = list(re.finditer(system + rb"UserController *: Finished processing BOOT_COMPLETED for u0\r?$",
                             log, re.M))
    triggers = list(re.finditer(STAMP + rb"(?:shell|2000) +[1-9]\d* +[1-9]\d* I VMcheck *: "
                                rb"starting web video probe after BOOT_COMPLETED\r?$", log, re.M))
    creates = list(re.finditer(system + rb"wm_create_activity *: \[(\d+),\d+,\d+," + PACKAGE
                               + rb"/([^\r\n]*)", log, re.M))
    starts = list(re.finditer(system + rb"am_proc_start *: \[(\d+),([1-9]\d*),(\d+)," + PACKAGE
                              + rb",([^\r\n]*)", log, re.M))
    if any(len(rows) != 1 for rows in (boots, triggers, creates, starts)):
        return False
    boot, trigger, create, start = boots[0], triggers[0], creates[0], starts[0]
    if not boot.end() < trigger.start() < create.start() < start.start():
        return False
    if not boot[1] == create[1] == start[1] or create[2] != b"0" or start[2] != b"0":
        return False
    component = rb"(?:" + PACKAGE + rb")?\.Probe"
    if not re.fullmatch(component + rb"," + PACKAGE + rb"\.VIDEO,NULL,NULL,\d+\]", create[3]):
        return False
    if not re.fullmatch(rb"(?:next-)?(?:top-)?activity,\{" + PACKAGE + rb"/" + component + rb"\}\]", start[5]):
        return False
    pid, uid = start[3], start[4]
    if not re.fullmatch(rb"1\d{4}", uid) or pid == start[1]:
        return False
    markers = list(re.finditer(STAMP + rb"(\S+) +(\d+) +(\d+) (\w) (MidWeb(?:Video|Probe|Canvas)) *: ([^\r\n]*)",
                               log, re.M))
    expected = REPEAT_EXPECTED if repeat else VIDEO_EXPECTED
    if window:
        expected = WINDOW_EXPECTED
    if [m[6] for m in markers] != expected or markers[0].start() <= start.end():
        return False
    if any(m.groups()[:5] != (uid, pid, pid, b"I", b"MidWebVideo") for m in markers):
        return False
    if peer_play_first:
        waits = list(re.finditer(STAMP + rb"(\S+) +(\d+) +(\d+) (\w) MidVideoDiag *: PEER_WAIT_PLAYING\r?$",
                                 log, re.M))
        if (not peer or len(waits) != 1 or waits[0].groups() != (uid, pid, pid, b"I")
                or not markers[1].end() < waits[0].start() < markers[2].start()):
            return False
    # Older APKs lack frame callbacks. If present, both must come from
    # the video Activity between the corresponding decode and window read.
    commits = list(re.finditer(STAMP + rb"(\S+) +(\d+) +(\d+) (\w) MidWebPixels *: committed=([^\r\n]*)",
                               log, re.M))
    layers = list(re.finditer(STAMP + rb"(\S+) +(\d+) +(\d+) (\w) MidWebPixels *: layer=([^\r\n]*)",
                              log, re.M))
    callbacks = list(re.finditer(STAMP + rb"(\S+) +(\d+) +(\d+) (\w) MidVideoDiag *: FRAME_CALLBACK\r?$",
                                 log, re.M))
    responses = list(re.finditer(STAMP + rb"(\S+) +(\d+) +(\d+) (\w) MidVideoDiag *: HTTP_([^\r\n]*)",
                                 log, re.M))
    if http or responses:
        if not window or software or layers or frame or callbacks or len(responses) != 1 or not commits:
            return False
        response = responses[0]
        if (response.groups() != (uid, pid, pid, b"I", b"PEER_PLAYED" if peer else b"206_COMPLETE")
                or not markers[-2].end() < response.start() < markers[-1].start()):
            return False
    sounds = list(re.finditer(STAMP + rb"(\S+) +(\d+) +(\d+) (\w) MidVideoDiag *: OPUS_([^\r\n]*)",
                              log, re.M))
    if opus or sounds:
        if len(responses) != 1 or [m[5] for m in sounds] != [b"MEDIA_ACTIVE", b"DECODED"]:
            return False
        if any(m.groups()[:4] != (uid, pid, pid, b"I") for m in sounds):
            return False
        if not (markers[4].end() < sounds[0].start() < markers[-2].start()
                and response.end() < sounds[1].start() < markers[-1].start()):
            return False
    if frame or callbacks:
        if not window or software or layers or not commits or len(callbacks) != 1:
            return False
        callback = callbacks[0]
        if (callback.groups() != (uid, pid, pid, b"I")
                or not markers[1].end() < callback.start() < markers[3].start()):
            return False
    if software or layers:
        if not window or len(layers) != 1 or not commits:
            return False
        layer = layers[0]
        if (layer.groups() != (uid, pid, pid, b"I", b"software")
                or not markers[1].end() < layer.start() < commits[0].start()):
            return False
    if commits:
        if not window or [m[5] for m in commits] != [b"first", b"last"]:
            return False
        for commit, event in zip(commits, (b"WINDOW_FIRST", b"WINDOW_LAST")):
            index = expected.index(event)
            if (commit.groups()[:4] != (uid, pid, pid, b"I")
                    or not markers[index - 1].end() < commit.start() < markers[index].start()):
                return False
    if repeat:
        # The isolated renderer can exit after WebView.destroy(). The hosting
        # Activity and application process must survive between both documents.
        during = log[start.end():markers[-1].start()]
        if re.search(rb"am_proc_died *: \[0," + pid + rb"," + PACKAGE + rb",", during):
            return False
        if re.search(STAMP + uid + rb" +" + pid + rb" +" + pid + rb" I wm_on_destroy_called *: "
                     rb"\[\d+," + PACKAGE + rb"\.Probe,", during, re.M):
            return False
    return not re.search(rb"am_(?:crash|anr) *: \[\d+,\d+," + PACKAGE + rb",", log)


def passed(log, *, video=False, video_repeat=False, video_window=False, video_window_software=False,
           video_window_frame=False, video_window_http=False, video_window_opus=False):
    video_window = video_window or video_window_software or video_window_frame or video_window_http or video_window_opus
    if video and (video_repeat or video_window):
        return False
    if video or video_repeat or video_window:
        return video_passed(log, repeat=video_repeat, window=video_window, software=video_window_software,
                            frame=video_window_frame, http=video_window_http, opus=video_window_opus)
    starts = list(re.finditer(STAMP + rb"1000 +\d+ +\d+ I am_proc_start: "
                              rb"\[0,([1-9]\d*),(1\d{4})," + PACKAGE + rb",([^\r\n]*)", log, re.M))
    if len(starts) != 1:
        return False
    pid, uid, component = starts[0].groups()
    # HostingRecord.isTypeActivity also covers asynchronous starts in TaskFragment.
    if not re.fullmatch(rb"(?:next-)?(?:top-)?activity,\{" + PACKAGE + rb"/(?:" + PACKAGE + rb")?\.Probe\}\]", component):
        return False
    tail = log[starts[0].end():]
    markers = re.findall(STAMP + uid + rb" +" + pid + rb" +" + pid
                         + rb" I MidWebProbe *: ([^\r\n]*)", tail, re.M)
    return markers == EXPECTED and not re.search(
        rb"am_(?:crash|anr) *: \[(?:" + pid + rb",0|0," + pid + rb")," + PACKAGE + rb",", tail)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--video-repeat", action="store_true", help="require two fresh documents in one Activity")
    modes.add_argument("--video-window", action="store_true", help="require both VP9 frames in the window")
    modes.add_argument("--video-window-opus", action="store_true",
                       help="also require Opus decode and an Android media playback callback")
    modes.add_argument("--video-window-http", action="store_true",
                       help="also require complete loopback range delivery before the verdict")
    modes.add_argument("--video-window-frame", action="store_true",
                       help="also require the video frame callback before the first Canvas report")
    modes.add_argument("--video-window-software", action="store_true",
                       help="also require software WebView draw evidence before the first frame commit")
    modes.add_argument("--video", action="store_true", help="require the explicit VP9 WebM canvas test")
    parser.add_argument("logcat", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        ok = passed(b"\n".join(read_local(p, 8 << 20) for p in args.logcat),
                    video=args.video, video_repeat=args.video_repeat, video_window=args.video_window,
                    video_window_software=args.video_window_software, video_window_frame=args.video_window_frame,
                    video_window_http=args.video_window_http, video_window_opus=args.video_window_opus)
    except (OSError, ValueError):
        parser.error("Expected nonempty regular logcat files up to 8 MiB each")
    result = "PASS VP9_WEBM_CANVAS" if args.video else "PASS DOM_PIXELCOPY"
    if args.video_repeat:
        result = "PASS VP9_WEBM_CANVAS_REPEAT"
    if args.video_window:
        result = "PASS VP9_WEBM_WINDOW"
    if args.video_window_opus:
        result = "PASS VP9_WEBM_WINDOW HTTP 206 Opus"
    if args.video_window_http:
        result = "PASS VP9_WEBM_WINDOW HTTP 206"
    if args.video_window_frame:
        result = "PASS VP9_WEBM_WINDOW frame callback"
    if args.video_window_software:
        result = "PASS VP9_WEBM_WINDOW software layer"
    print(result if ok else "Incomplete or failed WebView test")
    raise SystemExit(0 if ok else 2)
