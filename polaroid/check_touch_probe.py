#!/usr/bin/env python3
"""Check a private QEMU console and ordered Android uid/threadtime logs from the same boot."""
import argparse
from pathlib import Path
import re

from check_codec_probe import activity_start
from check_stock import read_local
from check_webview_probe import STAMP


PACKAGE = rb"org\.mid4x10\.touchprobe"
BOOT = rb"1000 +\d+ +\d+ I UserController *: Finished processing BOOT_COMPLETED for u0"
TRIGGER = rb"(?:shell|2000) +\d+ +\d+ I VMcheck *: starting touch probe after BOOT_COMPLETED"
EXPECTED = [b"START multitouch", b"READY display=1024x600", b"DEVICE silead_ts direct=1",
            b"PASS silead_ts tap down pair corners lift survivor up"]


def fixture(console, *, ready=False, resume=False, fault=False):
    registrations = re.findall(
        rb"^\[ *\d+\.\d+\] (input: silead_ts as /devices/i2c-(\d+)/\2-0040/input/input\d+)\r?$",
        console, re.M)
    if len(registrations) != 1:
        return False
    options = b"qmp_once=1 resume_test=1" if resume else b"qmp_once=1"
    if fault:
        if not resume:
            return False
        options += b" resume_fault=1"
    markers = [
        b"OF: fdt: Machine model: linux,dummy-virt",
        b"init: Loaded kernel module /lib/modules/silead.ko",
        b"init: Loading module /lib/modules/mid4x10_touch_test.ko with args '%s'" % options,
        registrations[0][0],
        *([b"mid4x10: resume retained firmware, IRQ restored",
           b"mid4x10: resume reloaded firmware, IRQ restored"] if resume else []),
        *([b"mid4x10: reset failed, IRQ masked",
           b"mid4x10: next resume restored IRQ after reset error"] if fault else []),
        b"mid4x10: virtual touch waiting for host",
        b"init: Loaded kernel module /lib/modules/mid4x10_touch_test.ko",
        b"mid4x10: replay requested",
        b"mid4x10: one replay completed",
    ]
    # Serial getty can leave its exact shell prompt before the asynchronous
    # IRQ message. Never strip arbitrary text or an echoed shell command.
    rows = re.findall(rb"^(?:console:/ \$ )?\[ *\d+\.\d+\] ([^\r\n]+)", console, re.M)
    expected = markers[:-2] if ready else markers
    return ([line for line in rows if line in markers] == expected
            and b"mid4x10: replay IRQ failed" not in console and b"Kernel panic" not in console)


def passed(console, log, *, ready=False, resume=False, fault=False):
    activity = activity_start(log, PACKAGE)
    if not activity or not fixture(console, ready=ready, resume=resume, fault=fault):
        return False
    pid, uid, start = activity
    boots = list(re.finditer(STAMP + BOOT + rb"\r?$", log, re.M))
    triggers = list(re.finditer(STAMP + TRIGGER + rb"\r?$", log, re.M))
    if len(boots) != 1 or len(triggers) != 1 or not boots[0].end() < triggers[0].start() < start:
        return False
    markers = list(re.finditer(STAMP + rb"(\S+) +(\d+) +(\d+) (\w) MidTouchProbe *: ([^\r\n]*)",
                               log, re.M))
    expected = EXPECTED[:2] if ready else EXPECTED
    return ([m[5] for m in markers] == expected and markers[0].start() > start
            and all(m.groups()[:4] == (uid, pid, pid, b"I") for m in markers))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ready", action="store_true", help="check readiness only, before QMP input")
    parser.add_argument("--resume", action="store_true", help="require both Silead PM callback cycles")
    parser.add_argument("--fault", action="store_true", help="require recovery from failed reset with --resume")
    parser.add_argument("--console", required=True, type=Path)
    parser.add_argument("logcat", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        ok = passed(read_local(args.console, 64 << 20),
                    b"\n".join(read_local(p, 8 << 20) for p in args.logcat), ready=args.ready,
                    resume=args.resume, fault=args.fault)
    except (OSError, ValueError):
        parser.error("Expected a regular console up to 64 MiB and logcat files up to 8 MiB each")
    result = "READY for one QMP gesture" if args.ready else "PASS QEMU Silead MotionEvent gesture"
    print(result if ok else "Incomplete or failed touch test")
    raise SystemExit(0 if ok else 2)
