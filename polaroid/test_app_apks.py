"""Private ARM32 WebView control and synthetic application metadata."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from check_app_apks import PACKAGES, metadata, preflight


def fixture(app="chrome", version=1, split="", minimum=29, abi=None):
    text = f"package: name='{PACKAGES[app]}' versionCode='{version}'"
    if split:
        text += f" split='{split}'"
    if minimum is not None:
        text += f"\nminSdkVersion:'{minimum}'"
    return text, {abi: {"libtest.so"}} if abi else {}


class ApkTest(unittest.TestCase):
    def test_base_and_split(self):
        for app in PACKAGES:
            base = fixture(app)
            arm = fixture(app, split="config.armeabi_v7a", minimum=None, abi="armeabi-v7a")
            self.assertEqual(preflight(PACKAGES[app], [arm, base]), ("1", 29, 1))
            self.assertEqual(preflight(PACKAGES[app], [fixture(app, abi="armeabi-v7a")]), ("1", 29, 1))

    def test_incomplete_or_wrong_set(self):
        base = fixture()
        arm = fixture(split="abi", abi="armeabi-v7a")
        for records in ([arm], [base], [base, base, arm], [base, arm, arm],
                        [base, arm, fixture(split="conflict", abi="armeabi-v7a")],
                        [fixture("youtube"), arm], [fixture(version=2), arm],
                        [fixture(minimum=38), arm], [fixture(minimum=None), arm],
                        [fixture(minimum="Preview"), arm], [fixture(abi="arm64-v8a")],
                        [base, arm, fixture(split="x86", abi="x86")]):
            with self.assertRaises(ValueError):
                preflight(PACKAGES["chrome"], records)

    def test_wrong_elf_under_arm_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "control.apk"
            with ZipFile(file, "w") as archive:
                archive.writestr("lib/armeabi-v7a/libtest.so", b"\x7fELF\x02" + bytes(32))
            result = subprocess.CompletedProcess([], 0, stdout=b"")
            with patch("check_app_apks.subprocess.run", return_value=result):
                with self.assertRaisesRegex(ValueError, "ARM32"):
                    metadata(file, "aapt2")

    @unittest.skipUnless(os.getenv("DW_VM_OUT"), "needs the local AOSP WebView control")
    def test_product_webview(self):
        out = Path(os.environ["DW_VM_OUT"])
        apk = out / "target/product/mid4x10/system/product/app/webview/webview.apk"
        record = metadata(apk, out / "host/linux-x86/bin/aapt2")
        _, minimum, count = preflight("com.android.webview", [record])
        self.assertEqual((minimum, count), (29, 2))
        for package in PACKAGES.values():
            with self.assertRaisesRegex(ValueError, "unexpected APK package"):
                preflight(package, [record])
