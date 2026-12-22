"""Receive the unchanged ARM PID 1 probe over a diskless guest's USB serial loop."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from pack_probe import check_probe_kernel
from ram.build import archive, build
from test_ram_abi import files
from watch_probe import SD_OK, FAIL


def check(log):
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
    before = lines[lines.index(ready) + 1:lines.index(down)]
    after = lines[lines.index(ready, lines.index(up) + 1) + 1:]
    for session in (before, after):
        if session.count(b"ACM RX " + SD_OK) < 2:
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

    @unittest.skipUnless(os.getenv("SD_ACM_KERNEL"), "needs separate dummy_hcd ARM test kernel")
    def test_acm(self):
        kernel = Path(os.environ["SD_ACM_KERNEL"])
        with self.assertRaisesRegex(ValueError, "virtual USB host"):
            check_probe_kernel(kernel.read_bytes(), sd_wait=True)
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "receiver"
            subprocess.run(["clang", "--target=armv7a-linux-gnueabi", "-marm", "-Oz", "-ffreestanding",
                            "-fno-stack-protector", "-fno-pie", "-nostdlib", "-static", "-fuse-ld=lld",
                            "-Wall", "-Wextra", "-Werror", Path(__file__).parent / "ram/acm_receiver.c",
                            "-o", binary], check=True)
            init = dict(files(build(sd_wait=True)))["init"]
            payload = Path(tmp) / "test.gz"
            payload.write_bytes(archive(init, [("sys", 0o40555, b""), ("receiver", 0o100755, binary.read_bytes())]))
            with self.assertRaises(subprocess.TimeoutExpired) as result:
                subprocess.run(["qemu-system-arm", "-M", "virt", "-cpu", "cortex-a7", "-m", "512",
                                "-nodefaults", "-nographic", "-serial", "stdio", "-no-reboot", "-nic", "none",
                                "-kernel", kernel, "-initrd", payload, "-append", "console=ttyAMA0 rdinit=/receiver"],
                               timeout=15, stdin=subprocess.DEVNULL, capture_output=True)
            log = result.exception.stdout or b""
            try:
                check(log)
            except ValueError as exc:
                self.fail(f"{exc}: {log[-1200:]!r}")
