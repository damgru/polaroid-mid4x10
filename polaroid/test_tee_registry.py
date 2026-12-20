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

    def test_keystore_records(self):
        found = b") Found android.system.keystore2.IKeystoreService/default in framework VINTF manifest.\n"
        log = (b"started service 'keystore2' has pid 67\n"
               b"started service 'exec 3 (/system/bin/mid4x10-keystore-test)' has pid 68\n"
               b"servicemanager: Caller(pid=68,uid=2000,sid=u:r:dumpstate:s0" + found +
               b"servicemanager: Caller(pid=67,uid=1017,sid=u:r:keystore:s0" + found +
               b"Service 'exec 3 (/system/bin/mid4x10-keystore-test)' (pid 68) exited with status 0 waiting\n"
               b"Received sys.powerctl='reboot'\nService 'keystore2' (pid 67) received SIGTERM\n")
        tee_registry.verify_keystore(log)
        for old, new in ((b"pid=67", b"pid=68"), (b"pid 68)", b"pid 66)"), (b"status 0", b"status 46"),
                         (b"dumpstate:s0", b"init:s0"), (b"SIGTERM", b"SIGABRT"),
                         (b"Received", b"Service 'keystore2' (pid 67) exited\nReceived"),
                         (b"Received", b"started service 'keystore2' has pid 72\nReceived")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                tee_registry.verify_keystore(log.replace(old, new, 1))

    def test_keystore_needs_registry(self):
        result = subprocess.run([sys.executable, "-B", SCRIPT, *["."] * 4, "--keystore"], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--keystore requires --registry", result.stderr)

    @unittest.skipUnless(all(os.getenv(k) for k in ENV), "needs ARM guest, registry client and policy")
    def test_keystore_guest(self):
        paths = [os.environ[k] for k in ENV]
        result = subprocess.run([sys.executable, "-B", SCRIPT, *paths[:4], "--registry", *paths[4:], "--keystore"],
                                capture_output=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        self.assertIn(b"keystore2 V6 remote security level passed", result.stdout)

    def test_entropy_result(self):
        log = (b"started service 'exec 3 (/system/bin/mid4x10-entropy)' has pid 67\n"
               b"Service 'exec 3 (/system/bin/mid4x10-entropy)' (pid 67) exited with status 0 waiting\n"
               b"Received sys.powerctl='reboot'")
        tee_registry.verify_entropy(log)
        for old, new in ((b"pid 67)", b"pid 68)"), (b"status 0", b"status 55"),
                         (b"Service 'exec 3", b"Service 'exec 4"), (b"Received", b"missing"),
                         (b"Service 'exec", b"Received sys.powerctl='reboot'\nService 'exec")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                tee_registry.verify_entropy(log.replace(old, new, 1))

    def test_entropy_needs_registry(self):
        result = subprocess.run([sys.executable, "-B", SCRIPT, *["."] * 4, "--entropy"], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--entropy requires --registry", result.stderr)

    @unittest.skipUnless(all(os.getenv(k) for k in (*ENV, "TEE_ENTROPY_PRIOR")),
                         "needs registry guest and firmware with and without RNG input")
    def test_entropy_guest(self):
        paths = [os.environ[k] for k in ENV]
        for bios, success in ((paths[3], True), (os.environ["TEE_ENTROPY_PRIOR"], False)):
            with self.subTest(success=success):
                result = subprocess.run([sys.executable, "-B", SCRIPT, *paths[:3], bios,
                                         "--registry", *paths[4:], "--entropy", "--keystore"],
                                        capture_output=True, timeout=100)
                if success:
                    self.assertEqual(result.returncode, 0, result.stderr[-1500:])
                    self.assertIn(b"PTA accepted 64 bytes", result.stdout)
                    self.assertIn(b"six services", result.stdout)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b"Android KeyMint entropy exchange failed", result.stderr)

    def test_agreement_records(self):
        log = (b"started service 'exec 3 (/system/bin/mid4x10-agreement)' has pid 67\n"
               b"Service 'exec 3 (/system/bin/mid4x10-agreement)' (pid 67) exited with status 0 waiting\n"
               b"Received sys.powerctl='reboot'")
        marker = b"I/TA: MID4X10 SharedSecret single-participant check returned\r\n"
        tee_registry.verify_agreement(log, marker * 2, False)
        for count in (0, 1, 3):
            with self.subTest(count=count), self.assertRaises(ValueError):
                tee_registry.verify_agreement(log, marker * count, False)
        with self.assertRaises(ValueError):
            tee_registry.verify_agreement(log, marker, True)
        with self.assertRaises(ValueError):
            tee_registry.verify_agreement(b"started service 'keystore2'\n" + log, marker * 2, False)
        with self.assertRaises(ValueError):
            tee_registry.verify_agreement(log.replace(b"status 0", b"status 56"), marker * 2, False)

    def test_agreement_needs_registry(self):
        result = subprocess.run([sys.executable, "-B", SCRIPT, *["."] * 4, "--agreement"], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--agreement requires --registry", result.stderr)

    @unittest.skipUnless(all(os.getenv(k) for k in (*ENV, "TEE_AGREEMENT_PRIOR")),
                         "needs registry guest and firmware with and without agreement")
    def test_agreement_guest(self):
        paths = [os.environ[k] for k in ENV]
        for bios, mode in ((paths[3], []), (paths[3], ["--keystore"]),
                           (os.environ["TEE_AGREEMENT_PRIOR"], ["--keystore"])):
            with self.subTest(keystore=bool(mode), current=bios == paths[3]):
                result = subprocess.run([sys.executable, "-B", SCRIPT, *paths[:3], bios,
                                         "--registry", *paths[4:], "--entropy", "--agreement", *mode],
                                        capture_output=True, timeout=100)
                if bios == paths[3]:
                    self.assertEqual(result.returncode, 0, result.stderr[-1500:])
                    self.assertIn(b"agreement passed via " + (b"keystore2" if mode else b"Binder probe"),
                                  result.stdout)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b"unexpected OP-TEE SharedSecret result count", result.stderr)

    def test_module_hash_needs_keystore(self):
        result = subprocess.run([sys.executable, "-B", SCRIPT, *["."] * 4, "--module-hash"], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--module-hash requires --keystore", result.stderr)

    @unittest.skipUnless(all(os.getenv(k) for k in (*ENV, "TEE_MODULE_TEST")),
                         "needs rebuilt ARM registry guest, deapexer and product APEX packages")
    def test_module_hash_guest(self):
        paths = [os.environ[k] for k in ENV]
        result = subprocess.run([sys.executable, "-B", SCRIPT, *paths[:4], "--registry", *paths[4:],
                                 "--keystore", "--agreement", "--entropy", "--module-hash"],
                                capture_output=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        self.assertIn(b"module hash matched three active APEX packages and rejected replacement", result.stdout)

    def test_digest(self):
        import hashlib
        versions = dict.fromkeys(tee_registry.MODULES, 1)
        versions["com.android.tzdata"] = 128
        # A leading zero keeps the version INTEGER positive.
        body = (b"\x30\x15\x04\x10com.android.i18n\x02\x01\x01"
                b"\x30\x18\x04\x12com.android.tzdata\x02\x02\x00\x80"
                b"\x30\x18\x04\x13com.android.runtime\x02\x01\x01")
        expected = hashlib.sha256(b"\x31\x4b" + body).digest()
        self.assertEqual(tee_registry.module_digest(versions), expected)
        for bad in ({}, {**versions, "unknown": 1}, {**versions, "com.android.i18n": 0}):
            with self.assertRaises(ValueError):
                tee_registry.module_digest(bad)

    def test_module_evidence(self):
        trace = ["apexd-bootstrap: Activated 3 packages."]
        trace.extend(f'apexd: Found "/apex/{name}@1" backed by file /system/apex/{name}.apex'
                     for name in tee_registry.MODULES)
        trace.extend(["apexd: 3 packages restored.", "apexd: Marking APEXd as activated",
                      "MID4X10-apex=activated", "apexd: getActivePackages received by ApexService",
                      "MID4X10-module-hash=true",
                      "started service 'exec 5 (/system/bin/mid4x10-modules)' has pid 99",
                      "Service 'exec 5 (/system/bin/mid4x10-modules)' (pid 99) exited with status 0 waiting",
                      "Received sys.powerctl='reboot'"])
        trace.extend(f"apexd-unmount-all: Unmounting /system/apex/{name}.apex mounted"
                     for name in tee_registry.MODULES)
        trace.append("Umounted /dev/block/mmcblk0p4:/metadata opts")
        log = "\n".join(trace).encode()
        accepted = b"I/TA: MID4X10 KeyMint accepted MODULE_HASH\n"
        tee_registry.verify_modules(log, accepted * 2)
        for old, new in ((b"3 packages restored", b"0 packages restored"), (b"com.android.i18n", b"wrong"),
                         (b"status 0", b"status 57"), (b"getActivePackages", b"missing"),
                         (b"module-hash=true", b"module-hash=false"), (b"Umounted", b"failed")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                tee_registry.verify_modules(log.replace(old, new, 1), accepted * 2)
        for count in (0, 1, 3):
            with self.assertRaises(ValueError):
                tee_registry.verify_modules(log, accepted * count)

    @unittest.skipUnless(all(os.getenv(k) for k in (*ENV, "TEE_WIFI_MAC_TEST")),
                         "needs the Wi-Fi HMAC profile and registry client")
    def test_wifi_mac_guest(self):
        paths = [os.environ[k] for k in ENV]
        result = subprocess.run([sys.executable, "-B", SCRIPT, *paths[:4], "--registry", *paths[4:],
                                 "--wifi-mac", "--protector", "--keystore", "--agreement",
                                 "--entropy", "--module-hash", "--vold"], capture_output=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        self.assertIn(b"Wi-Fi MAC randomization HMAC profile passed", result.stdout)

    def test_protector_requires_registry(self):
        result = subprocess.run([sys.executable, "-B", SCRIPT, *["."] * 4, "--protector"], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--protector requires --registry", result.stderr)

    @unittest.skipUnless(all(os.getenv(k) for k in (*ENV, "TEE_PROTECTOR_TEST")),
                         "needs the AES-enabled OP-TEE firmware and registry client")
    def test_protector_guest(self):
        paths = [os.environ[k] for k in ENV]
        result = subprocess.run([sys.executable, "-B", SCRIPT, *paths[:4], "--registry", *paths[4:],
                                 "--protector", "--keystore", "--agreement", "--entropy", "--module-hash", "--vold"],
                                capture_output=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        self.assertIn(b"rollback rejection and authenticated GCM decryption passed", result.stdout)

    def test_vold_requires_modules(self):
        result = subprocess.run([sys.executable, "-B", SCRIPT, *["."] * 4, "--vold"], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--vold requires --module-hash", result.stderr)

    @unittest.skipUnless(all(os.getenv(k) for k in (*ENV, "TEE_VOLD_TEST")),
                         "needs vold, vdc and the rebuilt OP-TEE lifecycle firmware")
    def test_vold_guest(self):
        paths = [os.environ[k] for k in ENV]
        result = subprocess.run([sys.executable, "-B", SCRIPT, *paths[:4], "--registry", *paths[4:],
                                 "--keystore", "--agreement", "--entropy", "--module-hash", "--vold"],
                                capture_output=True, timeout=100)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        self.assertIn(b"vdc and vold earlyBootEnded confirmed", result.stdout)

    def test_vold_evidence(self):
        log = (b"started service 'vold' has pid 91\n"
               b"started service 'exec 5 (/system/bin/vdc keymaster earlyBootEnded)' has pid 92\n"
               b"Caller(pid=91,uid=0,sid=u:r:vold:s0) Found android.system.vold.IVold/default "
               b"in framework VINTF manifest.\n"
               b"Service 'exec 5 (/system/bin/vdc keymaster earlyBootEnded)' (pid 92) exited with status 0 waiting\n"
               b"apexd: Marking APEXd as activated\nReceived sys.powerctl='reboot'\n"
               b"Calling /system/bin/vdc volume abort_fuse\nCalling /system/bin/vdc volume shutdown\n"
               b"Sending SIGKILL to service 'vold' (pid 91)")
        ended = b"I/TA: MID4X10 KeyMint confirmed early boot ended\n"
        sent = b"I/TA: MID4X10 KeyMint accepted MODULE_HASH\n"
        tee_registry.verify_vold(log, ended + sent)
        for incomplete in (sent, ended, sent + ended, ended * 2 + sent):
            with self.assertRaises(ValueError):
                tee_registry.verify_vold(log, incomplete)
        for old, new in ((b"pid=91", b"pid=92"), (b"status 0", b"status 1"), (b"abort_fuse", b"missing"),
                         (b"Received", b"Could not retrieve vold service\nReceived"),
                         (b"Received", b"Service 'vold' (pid 91) received SIGKILL\nReceived")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                tee_registry.verify_vold(log.replace(old, new, 1), ended + sent)
