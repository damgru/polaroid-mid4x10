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
    if lines.count(b"ACM receiver ready") != 1:
        raise ValueError("missing receiver")
    received = [line[7:] for line in lines[lines.index(b"ACM receiver ready") + 1:]
                if line.startswith(b"ACM RX ")]
    if received.count(SD_OK) < 2:
        raise ValueError("missing repeated SD wait report")


class ACMTest(unittest.TestCase):
    def test_require_host_side_frames(self):
        prefix = b"new high-speed USB device number 2 using dummy_hcd\nACM receiver ready\n"
        frame = b"ACM RX " + SD_OK + b"\r\n"
        check(prefix + frame * 2)
        for log in (frame * 2, prefix + frame, prefix + (SD_OK + b"\n") * 2,
                    prefix + frame * 2 + FAIL, prefix + frame * 2 + b"Kernel panic"):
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
            payload.write_bytes(archive(init, [("receiver", 0o100755, binary.read_bytes())]))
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
