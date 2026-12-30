"""Split APK guest evidence and optional private image integration."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

from audit_image import Ext4
from check_app_apks import metadata, preflight
from check_split_probe import verify_split
from prepare_vm_copy import prepare


LOG = b"""MID4X10-split-start
MID4X10-split-clean
Success: streamed 12345 bytes
Success: streamed 6789 bytes
Success
MID4X10-split-installed
MID4X10-split-matched
Status: ok
Activity: org.mid4x10.splitprobe/.Probe
API 37 config.armeabi_v7a JNI 32
MID4X10-split-loaded
MID4X10-split-focused
MID4X10-split-pass
"""


class SplitProbeTest(unittest.TestCase):
    def test_guest_output(self):
        verify_split(LOG + b"MID4X10-split-end\n")
        verify_split(b"echo MID4X10-split-start\n" + LOG.replace(b"\n", b"\r\n"))
        for line in LOG.splitlines(keepends=True):
            with self.subTest(line=line), self.assertRaises(ValueError):
                verify_split(LOG.replace(line, b""))

    def test_reject_ambiguous_or_wrong_run(self):
        for log in (LOG + LOG, LOG + b"MID4X10-split-fail\n",
                    LOG.replace(b"6789", b"0"), LOG.replace(b"JNI 32", b"JNI 64"),
                    LOG.replace(b"Status: ok", b"Status: timeout"),
                    LOG.replace(b".Probe", b".Other"), LOG.replace(b"matched", b"loaded"),
                    LOG.replace(b"Success\n", b"Failure\nSuccess\n"),
                    LOG.replace(b"API 37 config.armeabi_v7a JNI 32\n", b"") + b"API 37 config.armeabi_v7a JNI 32\n"):
            with self.subTest(log=log), self.assertRaises(ValueError):
                verify_split(log)

    def test_guest_abandons_partial_session(self):
        # Exercise the actual shell trap without a device or Android tools.
        script = Path(__file__).with_name("ram").joinpath("install_split.sh").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "MidSplitBase.bin").write_bytes(b"base")
            (root / "MidSplitArm.bin").write_bytes(b"arm")
            script = script.replace("/system/etc/", "./")
            stub = r"""
id() { echo 2000; }
getenforce() { echo Enforcing; }
getprop() { echo 37; }
am() { echo 0; }
cmd() {
    echo "$*" >> calls
    case "$2" in
        list) if [ "$scenario" = present ]; then echo "package:$pkg"; fi ;;
        install-create) echo 'Success: created install session [42]' ;;
        install-write) cat >> payload; [ "$6" = base.apk ] ;;
        install-abandon) return 0 ;;
        *) exit 99 ;;
    esac
}
"""
            for scenario in ("present", "interrupted"):
                calls = root / "calls"
                calls.write_text("")
                result = subprocess.run(["sh", "-c", stub + script], cwd=root,
                                        env=dict(os.environ, scenario=scenario), capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(b"MID4X10-split-installed", result.stdout)
                log = calls.read_text().splitlines()
                if scenario == "present":
                    self.assertEqual(len(log), 1)
                    self.assertFalse((root / "payload").exists())
                else:
                    self.assertEqual(log[1:], ["package install-create -R --user 0 -S 7",
                                               "package install-write -S 4 42 base.apk -",
                                               "package install-write -S 3 42 config.armeabi_v7a.apk -",
                                               "package install-abandon 42"])
                    self.assertEqual((root / "payload").read_bytes(), b"basearm")

    @unittest.skipUnless(all(os.getenv(key) for key in ("DW_SPLIT_SOURCE", "DW_WIDGET_AOSP", "DW_VM_OUT")),
                         "needs a private MID4X10 system, AOSP tree and product output")
    def test_private_image(self):
        src = Path(os.environ["DW_SPLIT_SOURCE"])
        aosp = Path(os.environ["DW_WIDGET_AOSP"])
        out = Path(os.environ["DW_VM_OUT"])
        product = out / "target/product/mid4x10"
        with tempfile.TemporaryDirectory(dir=src.parent) as tmp:
            root = Path(tmp)
            image = root / "system.raw"
            prepare(src, image, vm_split_probe=(aosp, product))
            fs = Ext4(image)
            self.assertEqual(fs.contents("/system/etc/install_split.bin"),
                             Path(__file__).with_name("ram").joinpath("install_split.sh").read_bytes())
            records, certs = [], []
            for name in ("MidSplitBase", "MidSplitArm"):
                apk = root / (name + ".apk")
                apk.write_bytes(fs.contents("/system/etc/" + name + ".bin"))
                records.append(metadata(apk, out / "host/linux-x86/bin/aapt2"))
                with ZipFile(apk) as archive:
                    self.assertEqual("classes.dex" in archive.namelist(), name == "MidSplitBase")
                report = subprocess.check_output([aosp / "prebuilts/jdk/jdk21/linux-x86/bin/java", "-jar",
                                                  aosp / "prebuilts/sdk/tools/linux/lib/apksigner.jar",
                                                  "verify", "--print-certs", apk])
                digests = re.findall(rb"^Signer #1 certificate SHA-256 digest: ([0-9a-f]{64})$", report, re.M)
                self.assertEqual(len(digests), 1)
                certs.append(digests[0])
            self.assertTrue(certs[0] == certs[1])
            self.assertEqual(records[0][1], {})
            self.assertEqual(records[1][1], {"armeabi-v7a": {"libmidabi.so"}})
            self.assertEqual(preflight("org.mid4x10.splitprobe", records), ("1", 37, 1))
            for name in ("com.android.chrome", "com.google.android.youtube"):
                with self.assertRaisesRegex(ValueError, "unexpected APK package"):
                    preflight(name, records)
            with self.assertRaisesRegex(ValueError, "existing split fixture"):
                prepare(image, root / "again.raw", vm_split_probe=(aosp, product))
            self.assertFalse((root / "again.raw").exists())
