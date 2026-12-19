#!/usr/bin/env python3
"""Boot the generated archive under an independent ARM kernel, with no disk."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

from build import build


def smoke(kernel):
    payload = build()
    if build() != payload:
        raise SystemExit("initramfs is not reproducible")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "initramfs.gz"
        path.write_bytes(payload)
        with subprocess.Popen([
            "qemu-system-arm", "-M", "virt", "-cpu", "cortex-a7", "-m", "1024",
            "-nodefaults", "-nographic", "-serial", "stdio", "-no-reboot",
            "-kernel", kernel, "-initrd", path, "-append", "console=ttyAMA0 rdinit=/init"
        ], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT) as proc:
            try:
                log, _ = proc.communicate(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                log, _ = proc.communicate()
            else:
                raise SystemExit(f"unexpected QEMU exit {proc.returncode}: {log[-1024:]!r}")
    log = log.replace(b"\r", b"")
    match = re.search(rb"MIDB147PCE51: ARM init entered\n[^\n]+\n"
                      rb"MemTotal:\s+[1-9][0-9]+ kB\nMIDB147PCE51: PID1 ready\n", log)
    if not match or b"Kernel panic" in log:
        raise SystemExit(f"ARM boot failed: {log[-1024:]!r}")
    print(match[0].decode(), end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    smoke(parser.parse_args().kernel)
