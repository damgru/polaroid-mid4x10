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
