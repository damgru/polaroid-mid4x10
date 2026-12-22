"""Receive the unchanged ARM PID 1 probe over a diskless guest's USB serial loop."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from pack_probe import check_probe_kernel
from ram.build import archive, build
from test_ram_abi import files
from watch_probe import SD_OK, FAIL, SNAPSHOT


def check(log, *, soft_connect=False, expected=SD_OK):
    lines = log.replace(b"\r\n", b"\n").splitlines()
    if any(tag in log for tag in (FAIL, b"Kernel panic", b"Restarting system", b"requesting reboot")):
        raise ValueError("unsuccessful guest")
    if not any(b"using dummy_hcd" in line for line in lines):
        raise ValueError("missing USB enumeration")
    ready = b"ACM receiver ready"
    down = b"ACM disconnected"
    up = b"ACM reconnect requested"
    if [line for line in lines if line in (ready, down, up)] != [ready, down, up, ready]:
        raise ValueError("missing ACM disconnect and reconnect sequence")
    first = lines.index(ready)
    second = lines.index(ready, lines.index(up) + 1)
    before = lines[first + 1:lines.index(down)]
    after = lines[second + 1:]
    if soft_connect:
        # A new tty alone could also result from toggling host authorization.
        pattern = re.compile(rb"usb 1-1: new high-speed USB device number (\d+) using dummy_hcd$")
        devices = [(i, m[1]) for i, line in enumerate(lines) if (m := pattern.search(line))]
        if len(devices) != 2 or devices[0][1] == devices[1][1]:
            raise ValueError("expected two distinct USB enumerations")
        if not devices[0][0] < first < lines.index(up) < devices[1][0] < second:
            raise ValueError("unexpected USB enumeration order")
        unplug = b"usb 1-1: USB disconnect, device number " + devices[0][1]
        if not any(line.endswith(unplug) for line in lines[first:lines.index(up)]):
            raise ValueError("missing USB disconnect")
        if b"error -71" in log or b"WARNING:" in log:
            raise ValueError("failed transfer or kernel warning during re-enumeration")
    for session in (before, after):
        if session.count(b"ACM RX " + expected) < 2:
            raise ValueError("missing repeated SD wait report on a connection")


class ACMTest(unittest.TestCase):
    def test_require_host_side_frames(self):
        prefix = b"new high-speed USB device number 2 using dummy_hcd\nACM receiver ready\n"
        reconnect = b"ACM disconnected\nACM reconnect requested\nACM receiver ready\n"
        frame = b"ACM RX " + SD_OK + b"\r\n"
        good = prefix + frame * 2 + reconnect + frame * 2
        check(good)
        for log in (frame * 4, prefix + frame * 4, good + FAIL, good + b"Kernel panic",
                    prefix + frame * 3 + reconnect + frame,
                    prefix + frame + reconnect + frame * 3,
                    prefix + frame * 2 + reconnect + (SD_OK + b"\n") * 2,
                    good.replace(b"ACM disconnected\n", b"")):
            with self.assertRaises(ValueError):
                check(log)

    def test_require_new_device_after_disconnect(self):
        frame = b"ACM RX " + SD_OK + b"\n"
        first = b"usb 1-1: new high-speed USB device number 2 using dummy_hcd\n"
        second = first.replace(b"number 2", b"number 3")
        drop = b"usb 1-1: USB disconnect, device number 2\n"
        pair = b"ACM receiver ready\n" + frame * 2
        good = first + pair + b"ACM disconnected\n" + drop + b"ACM reconnect requested\n" + second + pair
        check(good, soft_connect=True)
        for log in (good.replace(drop, b""), good.replace(second, first), good.replace(second, b""),
                    good.replace(second, b"") + second, good + second, good + b"error -71",
                    good.replace(first, b"").replace(drop, first + drop), good + b"WARNING: gs_close"):
            with self.assertRaises(ValueError):
                check(log, soft_connect=True)

    @unittest.skipUnless(os.getenv("SD_ACM_KERNEL"), "needs separate dummy_hcd ARM test kernel")
    def test_acm(self):
        self.run_guest(Path(os.environ["SD_ACM_KERNEL"]))

    @unittest.skipUnless(os.getenv("SD_ACM_REPLUG_KERNEL"), "needs loopback UDC restart patch")
    def test_soft_connect(self):
        self.run_guest(Path(os.environ["SD_ACM_REPLUG_KERNEL"]), soft_connect=True)

    @unittest.skipUnless(os.getenv("SD_ACM_REPLUG_KERNEL"), "needs loopback UDC restart patch")
    def test_snapshot_without_pmic(self):
        self.run_guest(Path(os.environ["SD_ACM_REPLUG_KERNEL"]), soft_connect=True, missing=True)

    def run_guest(self, kernel, *, soft_connect=False, missing=False):
        with self.assertRaisesRegex(ValueError, "virtual USB host"):
            check_probe_kernel(kernel.read_bytes(), sd_wait=True)
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "receiver"
            flags = ["-DACM_SOFT_CONNECT"] if soft_connect else []
            subprocess.run(["clang", *flags, "--target=armv7a-linux-gnueabi", "-marm", "-Oz", "-ffreestanding",
                            "-fno-stack-protector", "-fno-pie", "-nostdlib", "-static", "-fuse-ld=lld",
                            "-Wall", "-Wextra", "-Werror", Path(__file__).parent / "ram/acm_receiver.c",
                            "-o", binary], check=True)
            # Exercise the unchanged snapshot PID 1 with no module on the virtual host.
            init = dict(files(build(sd_wait=True, snapshot=b"absent" if missing else None)))["init"]
            payload = Path(tmp) / "test.gz"
            payload.write_bytes(archive(init, [("sys", 0o40555, b""), ("receiver", 0o100755, binary.read_bytes())]))
            with self.assertRaises(subprocess.TimeoutExpired) as result:
                subprocess.run(["qemu-system-arm", "-M", "virt", "-cpu", "cortex-a7", "-m", "512",
                                "-nodefaults", "-nographic", "-serial", "stdio", "-no-reboot", "-nic", "none",
                                "-kernel", kernel, "-initrd", payload, "-append", "console=ttyAMA0 rdinit=/receiver"],
                               timeout=15, stdin=subprocess.DEVNULL, capture_output=True)
            log = result.exception.stdout or b""
            try:
                check(log, soft_connect=soft_connect, expected=SNAPSHOT + b"unavailable" if missing else SD_OK)
            except ValueError as exc:
                self.fail(f"{exc}: {log[-1200:]!r}")
