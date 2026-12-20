#!/usr/bin/env python3
"""Check two private, passive Android USB reports from a dummy_hcd guest."""
import argparse
import hashlib
from pathlib import Path
import re


EXPECTED = {
    b"sys.usb.controller": b"dummy_udc.0",
    b"sys.usb.configfs": b"2",
    b"sys.usb.config": b"adb",
    b"sys.usb.state": b"adb",
    b"init.svc.adbd": b"running",
    b"ro.adb.secure": b"1",
    b"ro.secure": b"1",
    b"ro.debuggable": b"1",
    b"service.adb.tcp.port": b"",
}


def read(path, limit=4096):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("Invalid snapshot file")
    return path.read_bytes()


def snapshot(root, name):
    parts = {}
    manifest = bytearray()
    for ext in ("", ".props", ".err", ".rc"):
        data = read(root / (name + ext), 2 << 20 if not ext else 4096)
        parts[ext] = data
        digest = hashlib.sha256(data).hexdigest()
        manifest.extend(f"{digest}  {name}{ext}\n".encode())
    if manifest != read(root / (name + ".sha256")):
        raise ValueError("Snapshot digest mismatch")
    report = parts[""]
    if parts[".err"] or parts[".rc"] != b"0\n" or re.search(
            rb"permission denial|can.t find service|dump timeout|dump failed|SecurityException", report, re.I):
        raise ValueError("USB service dump failed")
    if sorted(parts[".props"].splitlines()) != sorted(k + b"=" + v for k, v in EXPECTED.items()):
        raise ValueError("Unexpected USB or ADB properties")
    if not report.startswith(b"USB MANAGER STATE (dumpsys usb):\n"):
        raise ValueError("Missing USB manager report")
    # DualDumpOutputStream emits a root block and two spaces per level.
    handlers = re.findall(rb"^  device_manager=\{\n    handler=\{\n(.*?)^    \}$", report, re.M | re.S)
    if len(handlers) != 1:
        raise ValueError("Missing or repeated device handler")
    for field in (b"current_functions_applied", b"connected", b"configured"):
        values = re.findall(rb"^      " + field + rb"=(.*)$", handlers[0], re.M)
        if values != [b"true"]:
            raise ValueError("Unconfirmed handler field " + field.decode())


def check(root):
    for name in ("usb", "usb.after"):
        snapshot(root, name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    try:
        check(parser.parse_args().directory)
    except (OSError, ValueError) as error:
        parser.error(str(error) if isinstance(error, ValueError) else "Cannot read private snapshots")
    print("PASS USB device manager configured in both snapshots")
