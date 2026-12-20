"""Correlate the Android init and servicemanager records in one boot."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

from ram import tee_registry


def fixture():
    trace = [
        b"MID4X10-manager-ready=true",
        b"started service 'vendor.mid4x10-keymint' has pid 64",
        b"started service 'exec 2 (/system/bin/mid4x10-keymint-client)' has pid 65",
    ]
    for caller in (b"64,uid=9999,sid=u:r:hal_keymint_default:s0", b"65,uid=1017,sid=u:r:keystore:s0"):
        for interface in (b"keymint.IKeyMintDevice", b"sharedsecret.ISharedSecret"):
            trace.append(b"servicemanager: Caller(pid=" + caller + b") Found android.hardware.security."
                         + interface + b"/default in device VINTF manifest.")
    trace.extend([b"Service 'exec 2 (/system/bin/mid4x10-keymint-client)' (pid 65) exited with status 0 waiting",
                  b"Received sys.powerctl='reboot'"])
    return b"\n".join(trace)


ENV = ("TEE_AOSP", "TEE_PRODUCT", "TEE_VIRT_KERNEL", "TEE_BOOT_BIOS", "TEE_REGISTRY_CLIENT", "TEE_POLICY")
SCRIPT = Path(__file__).with_name("ram") / "qemu_tee.py"


class RegistryTest(unittest.TestCase):
    def test_records(self):
        log = fixture()
        tee_registry.verify(log)
        for old, new in ((b"pid=64", b"pid=66"), (b"pid 65)", b"pid 64)"), (b"keystore:s0", b"init:s0"),
                         (b"status 0", b"status 1"), (b"ISharedSecret", b""), (b"IKeyMintDevice", b""),
                         (b"Service 'exec 2", b"Service 'exec 3"), (b"ready=true", b"ready=false"),
                         (b"Service 'exec", b"Received sys.powerctl='reboot'\nService 'exec")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                tee_registry.verify(log.replace(old, new, 1))

    def test_incompatible_modes(self):
        for flag in ("--wire", "--info"):
            result = subprocess.run([sys.executable, "-B", SCRIPT, *["."] * 4, "--registry", ".", ".", flag],
                                    capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"--registry cannot", result.stderr)

    @unittest.skipUnless(all(os.getenv(k) for k in ENV), "needs ARM guest, registry client and policy")
    def test_guest(self):
        paths = [os.environ[k] for k in ENV]
        result = subprocess.run([sys.executable, "-B", SCRIPT, *paths[:4], "--registry", *paths[4:]],
                                capture_output=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        self.assertIn(b"SharedSecret lookup and OP-TEE earlyBootEnded passed", result.stdout)
