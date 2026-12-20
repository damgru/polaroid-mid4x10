"""Compile the same version query against Android 17 and Linux ARM UAPI."""
import os
from pathlib import Path
import subprocess
import unittest


@unittest.skipUnless(os.getenv("TEE_AOSP") and os.getenv("TEE_KERNEL"),
                     "requires Android 17 sources and a prepared ARM kernel")
class TeeVersionTest(unittest.TestCase):
    def test_arm32_version_query(self):
        android = Path(os.environ["TEE_AOSP"])
        kernel = Path(os.environ["TEE_KERNEL"])
        clang = android / "prebuilts/clang/host/linux-x86/clang-r547379/bin/clang"
        probe = Path(__file__).with_name("ram") / "tee_version.c"
        bionic = android / "bionic/libc/kernel/uapi"
        command = [clang, "--target=armv7a-linux-androideabi37", "-ffreestanding",
                   "-nostdinc", "-std=c11", "-fsyntax-only"]
        with self.subTest(headers="bionic"):
            subprocess.run([*command, "-isystem", bionic / "asm-arm",
                            "-isystem", bionic, probe], check=True)
        with self.subTest(headers="Linux"):
            subprocess.run([*command, "-D__EXPORTED_HEADERS__",
                            "-isystem", kernel / "source/arch/arm/include/uapi",
                            "-isystem", kernel / "arch/arm/include/generated/uapi",
                            "-isystem", kernel / "source/include/uapi",
                            "-isystem", kernel / "include/generated/uapi", probe], check=True)


@unittest.skipUnless(all(os.getenv(k) for k in ("TEE_AOSP", "TEE_PRODUCT", "TEE_VIRT_BIOS",
                                                "TEE_VIRT_KERNEL", "TEE_CONTROL_KERNEL")),
                     "requires private ARM virt firmware and kernels with and without OP-TEE")
class TeeSessionTest(unittest.TestCase):
    def test_device_session_and_missing_driver(self):
        import sys
        script = Path(__file__).with_name("ram") / "qemu_tee.py"
        for kernel in ("TEE_VIRT_KERNEL", "TEE_CONTROL_KERNEL"):
            with self.subTest(kernel=kernel):
                result = subprocess.run([sys.executable, "-B", script, os.environ["TEE_AOSP"],
                                         os.environ["TEE_PRODUCT"], os.environ[kernel],
                                         os.environ["TEE_VIRT_BIOS"]], capture_output=True, timeout=70)
                if kernel == "TEE_VIRT_KERNEL":
                    self.assertEqual(result.returncode, 0, result.stderr[-400:])
                    self.assertIn(b"device.pta session passed", result.stdout)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b"no OP-TEE driver revision and Android client failed after mounts", result.stderr)

    @unittest.skipUnless(os.getenv("TEE_WIRE_BIOS"), "requires firmware with the ARM32 Rust early TA")
    def test_keymint_wire_transport(self):
        import sys
        script = Path(__file__).with_name("ram") / "qemu_tee.py"
        result = subprocess.run([sys.executable, "-B", script, os.environ["TEE_AOSP"],
                                 os.environ["TEE_PRODUCT"], os.environ["TEE_VIRT_KERNEL"],
                                 os.environ["TEE_WIRE_BIOS"], "--wire"],
                                capture_output=True, timeout=70)
        self.assertEqual(result.returncode, 0, result.stderr[-400:])
        self.assertIn(b"kmr-wire request, unavailable response and buffer checks passed", result.stdout)

    @unittest.skipUnless(os.getenv("TEE_INFO_BIOS"), "requires firmware with the KeyMintTa dispatcher")
    def test_keymint_dispatch(self):
        import sys
        script = Path(__file__).with_name("ram") / "qemu_tee.py"
        result = subprocess.run([sys.executable, "-B", script, os.environ["TEE_AOSP"],
                                 os.environ["TEE_PRODUCT"], os.environ["TEE_VIRT_KERNEL"],
                                 os.environ["TEE_INFO_BIOS"], "--info"],
                                capture_output=True, timeout=70)
        self.assertEqual(result.returncode, 0, result.stderr[-400:])
        self.assertIn(b"KeyMintTa SOFTWARE hardware info and command restrictions passed", result.stdout)

    @unittest.skipUnless(os.getenv("TEE_PARAMS_BIOS"), "requires firmware with the OP-TEE random provider")
    def test_keymint_parameters(self):
        import sys
        script = Path(__file__).with_name("ram") / "qemu_tee.py"
        result = subprocess.run([sys.executable, "-B", script, os.environ["TEE_AOSP"],
                                 os.environ["TEE_PRODUCT"], os.environ["TEE_VIRT_KERNEL"],
                                 os.environ["TEE_PARAMS_BIOS"], "--params"],
                                capture_output=True, timeout=70)
        self.assertEqual(result.returncode, 0, result.stderr[-400:])
        self.assertIn(b"shared secret parameters passed across two sessions", result.stdout)

    @unittest.skipUnless(os.getenv("TEE_BOOT_BIOS") and os.getenv("TEE_PARAMS_BIOS"),
                         "requires both boot-scoped and per-session test firmware")
    def test_keymint_reconnect(self):
        import sys
        script = Path(__file__).with_name("ram") / "qemu_tee.py"
        for firmware, option, passed in (("TEE_BOOT_BIOS", "--boot-state", True),
                                         ("TEE_PARAMS_BIOS", "--boot-state", False),
                                         ("TEE_BOOT_BIOS", "--params", False)):
            with self.subTest(firmware=firmware, option=option):
                result = subprocess.run([sys.executable, "-B", script, os.environ["TEE_AOSP"],
                                         os.environ["TEE_PRODUCT"], os.environ["TEE_VIRT_KERNEL"],
                                         os.environ[firmware], option],
                                        capture_output=True, timeout=70)
                if passed:
                    self.assertEqual(result.returncode, 0, result.stderr[-400:])
                    self.assertIn(b"after last session close", result.stdout)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b"OP-TEE wire exchange failed", result.stderr)

    @unittest.skipUnless(all(os.getenv(k) for k in ("TEE_BOOT_BIOS", "TEE_PARAMS_BIOS", "TEE_HAL_CLIENT")),
                         "requires the AOSP Rust HAL client and two lifetime profiles")
    def test_android_hal_client(self):
        self.check_hal("--hal", "TEE_HAL_CLIENT", b"Android HAL getHardwareInfo and two getSharedSecretParameters",
                       b"Android HAL reconnect test failed")

    @unittest.skipUnless(all(os.getenv(k) for k in ("TEE_BOOT_BIOS", "TEE_PARAMS_BIOS", "TEE_IPC_CLIENT")),
                         "requires the Binder HAL client and two lifetime profiles")
    def test_android_hal_ipc(self):
        self.check_hal("--ipc", "TEE_IPC_CLIENT", b"Remote Binder KeyMint and SharedSecret calls passed",
                       b"Android HAL remote validation failed")

    @unittest.skipUnless(all(os.getenv(k) for k in ("TEE_BOOT_BIOS", "TEE_PRIOR_BIOS", "TEE_EARLY_CLIENT")),
                         "requires lifecycle TA, earlier retained TA and Android HAL client")
    def test_android_early_boot_ended(self):
        import sys
        script = Path(__file__).with_name("ram") / "qemu_tee.py"
        for firmware, mode in (("TEE_BOOT_BIOS", "--early-boot-ended"),
                               ("TEE_PRIOR_BIOS", "--ipc"),
                               ("TEE_PRIOR_BIOS", "--early-boot-ended")):
            with self.subTest(firmware=firmware, mode=mode):
                result = subprocess.run([sys.executable, "-B", script, os.environ["TEE_AOSP"],
                                         os.environ["TEE_PRODUCT"], os.environ["TEE_VIRT_KERNEL"],
                                         os.environ[firmware], mode, os.environ["TEE_EARLY_CLIENT"]],
                                        capture_output=True, timeout=70)
                if mode == "--ipc":
                    self.assertEqual(result.returncode, 0, result.stderr[-400:])
                    self.assertIn(b"Remote Binder KeyMint", result.stdout)
                elif firmware == "TEE_PRIOR_BIOS":
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b"Android HAL initial boot state failed", result.stderr)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr[-400:])
                    self.assertIn(b"earlyBootEnded passed twice", result.stdout)

    def check_hal(self, mode, client, success, failure):
        import sys
        script = Path(__file__).with_name("ram") / "qemu_tee.py"
        for firmware in ("TEE_BOOT_BIOS", "TEE_PARAMS_BIOS"):
            with self.subTest(firmware=firmware):
                result = subprocess.run([sys.executable, "-B", script, os.environ["TEE_AOSP"],
                                         os.environ["TEE_PRODUCT"], os.environ["TEE_VIRT_KERNEL"],
                                         os.environ[firmware], mode, os.environ[client]],
                                        capture_output=True, timeout=70)
                if firmware == "TEE_BOOT_BIOS":
                    self.assertEqual(result.returncode, 0, result.stderr[-400:])
                    self.assertIn(success, result.stdout)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(failure, result.stderr)
