#!/usr/bin/env python3
"""Observe one physical USB port through a RAM probe and return to stock USB."""
import argparse
import os
from pathlib import Path
import re
import time

USB = Path("/sys/bus/usb/devices")
STOCK = ("2207", "0011")
PROBE = ("0525", "a4a7")
OK = b"MIDB147PCE51: PID1 and Binder 8 x3 OK"
FAIL = b"MIDB147PCE51: probe failed"


def identity(port):
    try:
        return tuple((port / name).read_text().strip() for name in ("idVendor", "idProduct"))
    except OSError:
        return None


def open_console(port):
    # Match the ACM node to this exact interface, even with other ACM devices.
    for node in Path("/sys/class/tty").glob("ttyACM*"):
        if port.resolve() in node.resolve().parents:
            try:
                return os.open("/dev/" + node.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY)
            except OSError:
                continue
    return None


def watch(port, timeout):
    previous = None
    seen = False
    report = None
    pending = b""
    fd = None
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            current = identity(port)
            if current != previous:
                if previous == PROBE and fd is not None:
                    os.close(fd)
                    fd = None
                if current == PROBE:
                    pending = b""
                    report = None
                state = {STOCK: "stock USB", PROBE: "CDC ACM", None: "disconnected"}
                print(state.get(current, "other USB mode"), flush=True)
                previous = current
            if current == PROBE:
                seen = True
                if fd is None:
                    fd = open_console(port)
                if fd is not None:
                    try:
                        data = os.read(fd, 4096)
                    except BlockingIOError:
                        data = b""
                    except OSError:
                        os.close(fd)
                        fd = None
                        data = b""
                    pending += data
                    if FAIL in pending:
                        report = False
                    elif OK in pending and report is None:
                        report = True
                    pending = pending[-max(len(OK), len(FAIL)):]
            elif seen and current == STOCK:
                if report is True:
                    print("Probe reported PID1 and Binder success. Verify Android boot separately.")
                    return 0
                print("Probe reported failure" if report is False else "No verified serial report")
                return 1
            time.sleep(0.1)
    finally:
        if fd is not None:
            os.close(fd)
    print("Timed out before seeing both CDC ACM and stock USB")
    return 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", help="Linux USB topology, e.g. 1-2.3")
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]+-[0-9]+(?:\.[0-9]+)*", args.port) or args.timeout < 1:
        parser.error("invalid USB port or timeout")
    raise SystemExit(watch(USB / args.port, args.timeout))
