#!/usr/bin/env python3
"""Observe one physical USB port through a RAM probe and return to stock USB."""
import argparse
import os
from pathlib import Path
import re
import time
import termios
import tty

USB = Path("/sys/bus/usb/devices")
STOCK = ("2207", "0011")
PROBE = ("0525", "a4a7")
OK = b"MIDB147PCE51: PID1 and Binder 8 x3 OK"
SD_OK = OK + b" SD WAIT"
SNAPSHOT = b"MIDB147PCE51: AXP192 "
SAMPLE = re.compile(SNAPSHOT + rb"REG95=[0-9a-f]{2} REG96=[0-9a-f]{2}")
CAMERA_SAMPLE = re.compile(SNAPSHOT + rb"REG92=[0-9a-f]{2} REG93=[0-9a-f]{2} REG94=[0-9a-f]{2}")
IOMUX = b"MIDB147PCE51: IOMUX "
# Only the SDIO pin fields in mask 0x0f3f and the low byte of BT are reported.
IRQ_SAMPLE = re.compile(IOMUX + rb"PMIC=[0-3],[01] RTC=[0-3],[01]")
IOMUX_SAMPLE = re.compile(IOMUX + rb"CMD=[0-3] SPK=[0-3] SD=0[0-9a-f][0-3][0-9a-f] BT=00[0-9a-f]{2}")
SNAPSHOT_PREFIXES = (SNAPSHOT, IOMUX)
FAIL = b"MIDB147PCE51: probe failed"


def identity(port):
    try:
        return tuple((port / name).read_text().strip() for name in ("idVendor", "idProduct"))
    except OSError:
        return None


def receive_only(path):
    # A default tty line discipline echoes bytes even on an O_RDONLY fd.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY)
    try:
        attrs = termios.tcgetattr(fd)
        tty.setraw(fd, termios.TCSANOW)
        return fd, attrs
    except BaseException:
        os.close(fd)
        raise


def close_console(console):
    fd, attrs = console
    try:
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except (OSError, termios.error):
        pass  # The USB interface normally disappears on reboot.
    finally:
        os.close(fd)


def open_console(port):
    # Match the ACM node to this exact interface, even with other ACM devices.
    for node in Path("/sys/class/tty").glob("ttyACM*"):
        if port.resolve() in node.resolve().parents:
            try:
                return receive_only("/dev/" + node.name)
            except (OSError, termios.error):
                continue
    return None


def watch(port, timeout, *, sd_wait=False, snapshot=False, camera_snapshot=False, iomux_snapshot=False, irq_snapshot=False):
    if sum((sd_wait, snapshot, camera_snapshot, iomux_snapshot, irq_snapshot)) > 1:
        raise ValueError("choose a single probe profile")
    expected = SD_OK if sd_wait else OK
    pattern = None
    if snapshot:
        pattern = SAMPLE
    elif camera_snapshot:
        pattern = CAMERA_SAMPLE
    elif irq_snapshot:
        pattern = IRQ_SAMPLE
    elif iomux_snapshot:
        pattern = IOMUX_SAMPLE
    required = 2 if sd_wait or pattern else 1
    previous = None
    seen = False
    report = None
    pending = b""
    console = None
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            current = identity(port)
            if current != previous:
                if previous == PROBE and console is not None:
                    close_console(console)
                    console = None
                if current == PROBE:
                    pending = b""
                    report = None
                    matches = 0
                    sample = None
                state = {STOCK: "stock USB", PROBE: "CDC ACM", None: "disconnected"}
                print(state.get(current, "other USB mode"), flush=True)
                previous = current
            if current == PROBE:
                seen = True
                if console is None:
                    console = open_console(port)
                if console is not None:
                    try:
                        data = os.read(console[0], 4096)
                    except BlockingIOError:
                        data = b""
                    except OSError:
                        close_console(console)
                        console = None
                        pending = b""
                        report = False
                        data = b""
                    pending += data
                    if FAIL in pending:
                        report = False
                    lines = pending.split(b"\n")
                    pending = lines.pop()
                    lines = [line.removesuffix(b"\r") for line in lines]
                    # Each PID 1 build emits exactly one profile for its lifetime.
                    if any((line in (OK, SD_OK) and (pattern or line != expected))
                           or (line.startswith(SNAPSHOT_PREFIXES) and not pattern) for line in lines):
                        report = False
                    if pattern:
                        for line in lines:
                            if not line.startswith(SNAPSHOT_PREFIXES):
                                continue
                            if not pattern.fullmatch(line) or sample not in (None, line):
                                report = False
                                break
                            sample = line
                            matches += 1
                        if report is None and matches >= required:
                            report = True
                            print(sample.decode("ascii"), flush=True)
                            print("No automatic reboot. Waiting for stock USB.", flush=True)
                    elif report is None:
                        matches += lines.count(expected)
                        if matches >= required:
                            report = True
                            if sd_wait:
                                print("Two SD WAIT reports received. No automatic reboot. "
                                      "Waiting for stock USB.", flush=True)
                    # A truncated tail must never turn into a complete success line.
                    if len(pending) > 64:
                        pending = b"!" + pending[-len(FAIL):]
            elif seen and current == STOCK:
                if report is True:
                    if pattern:
                        source = "IOMUX" if iomux_snapshot or irq_snapshot else "AXP192"
                        print(f"Verified two identical {source} reports and stock USB return.")
                    else:
                        print("Probe reported PID1 and Binder success. Verify Android boot separately.")
                    return 0
                print("Probe reported failure" if report is False else "No verified serial report")
                return 1
            time.sleep(0.1)
    finally:
        if console is not None:
            close_console(console)
    print("Timed out before seeing both CDC ACM and stock USB")
    return 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", help="Linux USB topology, e.g. 1-2.3")
    parser.add_argument("--timeout", type=int, default=180)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--snapshot", action="store_true", help="require two identical AXP192 samples")
    mode.add_argument("--camera-snapshot", action="store_true",
                      help="require two identical AXP192 camera GPIO samples")
    mode.add_argument("--irq-snapshot", action="store_true",
                      help="require two identical PMIC and RTC IRQ pin reports")
    mode.add_argument("--iomux-snapshot", action="store_true",
                      help="require two identical SDIO and Bluetooth pin mux samples")
    mode.add_argument("--sd-wait", action="store_true",
                        help="require two SD WAIT reports on one connection before stock USB returns")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]+-[0-9]+(?:\.[0-9]+)*", args.port) or args.timeout < 1:
        parser.error("invalid USB port or timeout")
    raise SystemExit(watch(USB / args.port, args.timeout, sd_wait=args.sd_wait,
                           snapshot=args.snapshot, camera_snapshot=args.camera_snapshot,
                           iomux_snapshot=args.iomux_snapshot, irq_snapshot=args.irq_snapshot))
