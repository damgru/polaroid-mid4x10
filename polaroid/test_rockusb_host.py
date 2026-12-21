"""Run a pinned host client only inside an empty bubblewrap USB simulation."""
from binascii import crc_hqx
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import test_rockusb_reset
from check_miniloader import REFERENCE

HOST = "4768370e5471067e93479050950b1cc9834b5baff7803d3db60ab46a9889b94f"


@unittest.skipUnless(all(os.getenv(k) for k in ("ROCKUSB_HOST", "MINI_LOADER", "SD_SELECTOR")),
                     "requires private RockUSB fixtures")
class HostTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cls.trace = root / "trace"
        cls.box = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session",
                   "--clearenv", "--cap-drop", "ALL", "--dev", "/dev", "--tmpfs", "/tmp",
                   "--chdir", "/tmp", "--bind", cls.trace, "/trace",
                   "--setenv", "LD_LIBRARY_PATH", "/lib64"]
        for var, name, digest in (("ROCKUSB_HOST", "tool", HOST),
                                  ("MINI_LOADER", "MiniLoader.bin", REFERENCE)):
            data = Path(os.environ[var]).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"unrecognized {var}")
            path = root / name
            path.write_bytes(data)
            path.chmod(0o500 if name == "tool" else 0o400)
            cls.box.extend(["--ro-bind", path, "/" + name])
        cls.image = (root / "MiniLoader.bin").read_bytes()
        for lib in ("ld-linux-x86-64.so.2", "libstdc++.so.6", "libgcc_s.so.1",
                    "libm.so.6", "libc.so.6"):
            cls.box.extend(["--ro-bind", "/lib/x86_64-linux-gnu/" + lib, "/lib64/" + lib])
        mock = root / "mock.so"
        subprocess.run(["cc", "-Wall", "-Werror", "-fPIC", "-shared", "-o", mock,
                        Path(__file__).with_name("rockusb_mock.c")], check=True)
        cls.box.extend(["--ro-bind", mock, "/lib64/libusb-1.0.so.0"])

    def capture(self, command, fault):
        self.trace.write_bytes(b"")
        args = self.box.copy()
        if command != "boot":
            args.extend(["--setenv", "LOADER", "1"])
        if fault:
            args.extend(["--setenv", "FAULT", str(fault)])
        args.extend(["/tool", command])
        if command == "boot":
            args.append("/MiniLoader.bin")
        result = subprocess.run(args, timeout=10, capture_output=True)
        self.assertEqual(result.returncode, 1 if fault else 0, result.stderr[:200])
        records = []
        with self.trace.open("rb") as f:
            while line := f.readline():
                index, size = map(int, line.split())
                payload = f.read(size)
                self.assertEqual(len(payload), size)
                records.append((index, payload))
        return records

    def test_reset(self):
        arm = test_rockusb_reset.ResetTest()
        for command, mode in (("reboot", 0), ("reboot-maskrom", 3)):
            for fault in (False, True):
                with self.subTest(command=command, fault=fault):
                    records = self.capture(command, fault)
                    self.assertEqual([ep for ep, _ in records], [1, 0x81])
                    cbw, csw = (data for _, data in records)
                    tag = cbw[4:8]
                    self.assertEqual(cbw, b"USBC" + tag + bytes(6) + bytes([6, 255, mode]) + bytes(14))
                    self.assertEqual(csw, b"USBS" + tag + bytes(4) + bytes([fault]))
                    if not fault:
                        self.assertEqual(arm.replay(mode, cbw), arm.replay(mode))

    def test_boot(self):
        expected = []
        for index, data in ((0x471, self.image[330:4426]), (0x472, self.image[4426:49482])):
            expected.extend((index, data[i:i+4096]) for i in range(0, len(data), 4096))
            expected.append((index, crc_hqx(data, 0xffff).to_bytes(2, "big")))
        for fault in (False, True, "short"):
            with self.subTest(fault=fault):
                actual = self.capture("boot", fault)
                packets = expected[:3] if fault == "short" else expected[:1] if fault else expected
                self.assertEqual(len(actual), len(packets))
                for i, (packet, want) in enumerate(zip(actual, packets)):
                    self.assertTrue(packet == want, f"wrong transfer {i}")
