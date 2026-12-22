#!/usr/bin/env python3
"""Verify one synthetic ARM Android 17 software AVC run from ordered uid/threadtime logs."""
import argparse
from pathlib import Path
import re

from check_stock import read_local, require
from check_webview_probe import STAMP


PACKAGE = rb"org\.mid4x10\.codecprobe"
EXPECTED = [b"START", b"DECODER c2.android.avc.decoder",
            *(f"FRAME index={i} ptsUs={1000000 + i * 100000}".encode() for i in range(4)),
            b"PASS AVC_YUV420_EOS"]


def activity_start(log, package):
    starts = list(re.finditer(STAMP + rb"1000 +\d+ +\d+ I am_proc_start *: "
                              rb"\[0,([1-9]\d*),(1\d{4})," + package + rb",([^\r\n]*)", log, re.M))
    if len(starts) != 1:
        return None
    pid, uid, component = starts[0].groups()
    if not re.fullmatch(rb"(?:next-)?(?:top-)?activity,\{" + package + rb"/(?:" + package + rb")?\.Probe\}\]", component):
        return None
    if re.search(rb"am_(?:crash|anr) *: \[(?:" + pid + rb",0|0," + pid + rb"),"
                 + package + rb",", log[starts[0].end():]):
        return None
    return pid, uid, starts[0].end()


def passed(log, *, basic_input=False, surface=False):
    activity = activity_start(log, PACKAGE)
    if not activity:
        return False
    pid, uid, start = activity
    # START comes from Activity.onCreate. All other events must be emitted by
    # one background thread in that process, including any failure marker.
    tag = b"MidSurfaceProbe" if surface else b"MidCodecProbe"
    expected = EXPECTED[:-1] + [b"PASS AVC_SURFACE_PIXELCOPY_EOS"] if surface else EXPECTED
    markers = list(re.finditer(STAMP + rb"(\S+) +(\d+) +(\d+) (\w) (Mid(?:Codec|Surface)Probe) *: ([^\r\n]*)",
                               log, re.M))
    if [m[6] for m in markers] != expected or any(m[5] != tag for m in markers) or markers[0].start() <= start:
        return False
    if surface:
        boots = list(re.finditer(STAMP + rb"1000 +\d+ +\d+ I UserController *: Finished processing BOOT_COMPLETED for u0\r?$",
                                 log, re.M))
        requests = list(re.finditer(STAMP + rb"(?:shell|2000) +\d+ +\d+ I VMcheck *: starting surface probe on AIDL\r?$",
                                    log, re.M))
        if len(boots) != 1 or len(requests) != 1 or not boots[0].end() < requests[0].start() < start:
            return False
    if basic_input:
        pools = re.findall(
            STAMP + uid + rb" +" + pid + rb" +[1-9]\d* D CCodecBufferChannel *: "
            rb"\[c2\.android\.avc\.decoder#\d+\] ([^\r\n]*input block pool[^\r\n]*)",
            log[markers[0].end():markers[1].start()], re.M)
        if pools != [b"Using basic input block pool with poolID 0 => got 0 - OK (0)"]:
            return False
    worker = markers[1][3]
    if worker in (b"0", pid):
        return False
    for i, marker in enumerate(markers):
        if marker.groups()[:4] != (uid, pid, worker if i else pid, b"I"):
            return False
    return True


def installed_path(report, *, surface=False):
    """Accept only PackageManager's two random 16-byte tokens on internal data."""
    token = rb"[a-zA-Z0-9_-]{22}=="
    action = rb"act=" + PACKAGE + rb"\.SURFACE " if surface else rb"(?![^\n]*act=org\.mid4x10\.codecprobe\.SURFACE )[^\n]*"
    match = re.fullmatch(
        rb"installing\nSuccess\npackage:/data(/app/~~" + token + rb"/" + PACKAGE + rb"-" + token
        + rb"/base\.apk)\nlaunching\nStarting: Intent \{ " + action + rb"cmp=" + PACKAGE
        + rb"/(?:org\.mid4x10\.codecprobe)?\.Probe \}\ndispatched\n", report)
    require(match, "incomplete user APK installation or launch")
    return match[1].decode("ascii")


def check_package(data, fixture, log, *, surface=False):
    """Compare the user APK to the private input and follow its new process."""
    from audit_image import Ext4
    fs = Ext4(data)
    path = installed_path(fs.contents("/local/tmp/install-codec.txt"), surface=surface)
    require(fixture and fs.contents(path) == fixture, "installed APK differs from the signed fixture")
    boot = list(re.finditer(STAMP + rb"1000 +\d+ +\d+ I UserController *: "
                           rb"Finished processing BOOT_COMPLETED for u0$", log, re.M))
    activity = activity_start(log, PACKAGE)
    require(len(boot) == 1 and activity and boot[0].end() < activity[2], "expected post-boot codec activity")


def check_install(data, fixture, log, *, surface=False):
    check_package(data, fixture, log, surface=surface)
    require(passed(log, surface=surface), "incomplete installed Android AVC decoder test")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logcat", nargs="+", type=Path)
    parser.add_argument("--surface", action="store_true",
                        help="require post-boot Surface output checked with PixelCopy")
    parser.add_argument("--basic-input", action="store_true",
                        help="also require successful use of the basic linear Codec2 input pool")
    args = parser.parse_args()
    try:
        ok = passed(b"\n".join(read_local(p, 8 << 20) for p in args.logcat), basic_input=args.basic_input,
                    surface=args.surface)
    except (OSError, ValueError):
        parser.error("Expected nonempty regular logcat files up to 8 MiB each")
    result = "PASS AVC_SURFACE_PIXELCOPY_EOS" if args.surface else "PASS AVC_YUV420_EOS"
    print(result if ok else "Incomplete or failed AVC test")
    raise SystemExit(0 if ok else 2)
