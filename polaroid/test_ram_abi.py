"""Check ARM entry point encoding inside the actual newc archive."""
import gzip
import os
from pathlib import Path
import subprocess
import tempfile
import shutil
import struct
import unittest

from ram.build import build
import watch_probe


def files(payload):
    data = gzip.decompress(payload)
    start = 0
    while True:
        if data[start:start + 6] != b"070701":
            raise ValueError("invalid newc magic")
        size = int(data[start + 54:start + 62], 16)
        length = int(data[start + 94:start + 102], 16)
        path = data[start + 110:start + 110 + length - 1].decode()
        if path == "TRAILER!!!":
            return
        body = (start + 110 + length + 3) & ~3
        yield path, data[body:body + size]
        start = (body + size + 3) & ~3


@unittest.skipUnless(shutil.which("clang") and shutil.which("ld.lld"), "requires clang and lld")
class RamAbiTest(unittest.TestCase):
    def test_default_and_thumb(self):
        for thumb in (False, True):
            with self.subTest(thumb=thumb):
                contents = dict(files(build(thumb=thumb)))
                self.assertEqual(set(contents), {"init", "proc", "dev", "dev/console"})
                binary = contents["init"]
                for marker in (watch_probe.OK, watch_probe.FAIL):
                    self.assertIn(marker + b"\n\0", binary)
                self.assertEqual(binary[:6], b"\x7fELF\x01\x01")
                self.assertEqual(struct.unpack_from("<H", binary, 18)[0], 40)
                self.assertEqual(struct.unpack_from("<I", binary, 24)[0] & 1, int(thumb))

    def test_sd_wait(self):
        for thumb in (False, True):
            payload = build(thumb=thumb, sd_wait=True)
            self.assertEqual(payload, build(thumb=thumb, sd_wait=True))
            contents = dict(files(payload))
            self.assertEqual(set(contents), {"init", "proc", "dev", "dev/console"})
            binary = contents["init"]
            for marker in (watch_probe.SD_OK, watch_probe.FAIL):
                self.assertIn(marker + b"\n\0", binary)
            for marker in (b"requesting reboot", b"/dev/block", b"/dev/mmc", watch_probe.OK + b"\n"):
                self.assertNotIn(marker, binary)
        for option in (dict(first_stage=True), dict(stock_disk=True), dict(recovery_diagnostic=True),
                       dict(recovery_sd=True), dict(extra=[("etc", 0o40755, b"")])):
            with self.assertRaises(ValueError):
                build(sd_wait=True, **option)

    def test_snapshot_only(self):
        for options in ({}, {"sd_wait": True, "panel": True}, {"sd_wait": True, "first_stage": True}):
            with self.assertRaises(ValueError):
                build(snapshot=b"fixture", **options)
        contents = dict(files(build(sd_wait=True, snapshot=b"fixture")))
        self.assertEqual(set(contents), {"init", "proc", "dev", "dev/console", "sys", "mid4x10_snapshot.ko"})
        self.assertEqual(contents["mid4x10_snapshot.ko"], b"fixture")
        self.assertIn(b"/sys/bus/i2c/devices/0-0034/snapshot", contents["init"])
        for marker in (b"requesting reboot", b"/dev/mmc", watch_probe.SD_OK, b"mid4x10_bus_test"):
            self.assertNotIn(marker, contents["init"])

    def test_camera_snapshot_requires_matching_module(self):
        for module in (None, b"old radio module"):
            with self.assertRaisesRegex(ValueError, "camera-capable"):
                build(sd_wait=True, snapshot=module, camera_snapshot=True)
        module = b"parmtype=camera:bool\0"
        for thumb in (True, False):
            radio = dict(files(build(thumb=thumb, sd_wait=True, snapshot=module)))
            camera = dict(files(build(thumb=thumb, sd_wait=True, snapshot=module, camera_snapshot=True)))
            self.assertEqual(set(camera), set(radio))
            self.assertEqual(camera["mid4x10_snapshot.ko"], module)
            self.assertIn(b"camera=1\0", camera["init"])
            self.assertNotIn(b"camera=1", radio["init"])
            for marker in (b"requesting reboot", b"/dev/mmc", b"mid4x10_bus_test", b"mid4x10_power"):
                self.assertNotIn(marker, camera["init"])

    def test_mux_uses_only_cached_grf_report(self):
        module = b"name=mid4x10_iomux\0"
        for args in (dict(snapshot=module), dict(iomux_snapshot=True),
                     dict(iomux_snapshot=True, snapshot=b"name=mid4x10_snapshot\0"),
                     dict(iomux_snapshot=True, snapshot=module, camera_snapshot=True)):
            with self.assertRaisesRegex(ValueError, "IOMUX"):
                build(sd_wait=True, **args)
        for thumb in (True, False):
            mux = dict(files(build(thumb=thumb, sd_wait=True, snapshot=module, iomux_snapshot=True)))
            self.assertEqual(mux["mid4x10_snapshot.ko"], module)
            self.assertIn(b"/sys/module/mid4x10_iomux/parameters/snapshot", mux["init"])
            for marker in (b"/sys/bus/i2c", b"AXP192", b"/dev/mmc", b"requesting reboot"):
                self.assertNotIn(marker, mux["init"])

    def test_irq_uses_only_irq_capable_grf_module(self):
        old = b"name=mid4x10_iomux\0"
        module = old + b"parmtype=irq_pins:bool\0"
        for args in (dict(snapshot=old), dict(snapshot=module, iomux_snapshot=True),
                     dict(snapshot=module, camera_snapshot=True), dict(snapshot=module[20:])):
            with self.assertRaises(ValueError):
                build(sd_wait=True, irq_snapshot=True, **args)
        for thumb in (True, False):
            for irq in (True, False):
                data = dict(files(build(thumb=thumb, sd_wait=True, snapshot=module,
                                        iomux_snapshot=not irq, irq_snapshot=irq)))
                self.assertEqual(b"irq_pins=1\0" in data["init"], irq)
                self.assertIn(b"/sys/module/mid4x10_iomux/parameters/snapshot", data["init"])
                for marker in (b"/sys/bus/i2c", b"AXP192", b"/dev/mmc", b"requesting reboot"):
                    self.assertNotIn(marker, data["init"])

    def test_wait_panel_opt_in(self):
        with self.assertRaisesRegex(ValueError, "requires SD wait"):
            build(panel=True)
        for thumb in (True, False):
            plain = dict(files(build(sd_wait=True, thumb=thumb)))["init"]
            panel = dict(files(build(sd_wait=True, panel=True, thumb=thumb)))["init"]
            self.assertNotIn(b"/dev/fb0", plain)
            self.assertIn(b"/dev/fb0", panel)
            self.assertIn(watch_probe.SD_OK, panel)
            self.assertNotIn(b"requesting reboot", panel)

    def test_recovery_diagnostic(self):
        payload = build(recovery_diagnostic=True)
        self.assertEqual(payload, build(recovery_diagnostic=True))
        contents = dict(files(payload))
        self.assertEqual(set(contents), {"init", "proc", "dev", "dev/console"})
        binary = contents["init"]
        self.assertIn(b"MID4X10: recovery diagnostic waiting", binary)
        for marker in (b"/dev/block", b"/cache", b"/dev/ttyGS0", b"requesting reboot", b"binderfs"):
            self.assertNotIn(marker, binary)
        for option in (dict(first_stage=True), dict(stock_disk=True),
                       dict(extra=[("etc", 0o40755, b"")])):
            with self.assertRaises(ValueError):
                build(recovery_diagnostic=True, **option)

    @unittest.skipUnless(os.getenv("RECOVERY_VIRT_KERNEL"), "needs separate ARM virt kernel")
    def test_recovery_diagnostic_console(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "init.gz"
            archive.write_bytes(build(recovery_diagnostic=True))
            command = ["qemu-system-arm", "-M", "virt", "-cpu", "cortex-a7", "-m", "1024",
                       "-nodefaults", "-nographic", "-serial", "stdio", "-no-reboot", "-nic", "none",
                       "-kernel", os.environ["RECOVERY_VIRT_KERNEL"], "-initrd", str(archive),
                       "-append", "console=ttyAMA0 rdinit=/init"]
            # PID 1 must stay alive. The host terminates the diskless VM.
            with self.assertRaises(subprocess.TimeoutExpired) as result:
                subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=8)
            log = (result.exception.stdout or b"").replace(b"\r", b"")
            self.assertRegex(log, rb"MID4X10: recovery diagnostic entered\n[^\n]+\n"
                                  rb"MemTotal:\s+[1-9]\d* kB\nMID4X10: recovery diagnostic waiting\n")
            self.assertNotIn(b"Kernel panic", log)
            self.assertNotIn(b"Restarting system", log)

    def test_optional_files_do_not_leak_into_normal_archive(self):
        extra = [("system", 0o40755, b""), ("system/file", 0o100644, b"example")]
        test = dict(files(build(thumb=True, extra=extra)))
        self.assertEqual(test["system/file"], b"example")
        self.assertNotIn("system", dict(files(build())))
