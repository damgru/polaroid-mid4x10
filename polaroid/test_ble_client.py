"""Check the disposable VHCI scanner's permissions and synthetic data verifier."""
import os
from pathlib import Path
import shutil
import unittest
from xml.etree import ElementTree

from android.build_ble_probe import SOURCE, host_tests


class BleClientTest(unittest.TestCase):
    def test_manifest(self):
        manifest = ElementTree.parse(SOURCE / "AndroidManifest.xml").getroot()
        key = "{http://schemas.android.com/apk/res/android}"
        self.assertEqual(manifest.get("package"), "org.mid4x10.bleprobe")
        permissions = [elem.attrib for elem in manifest if elem.tag.startswith("uses-permission")]
        self.assertEqual(permissions, [{key + "name": "android.permission.BLUETOOTH_SCAN",
                                        key + "usesPermissionFlags": "neverForLocation"}])
        activity, = manifest.findall("application/activity")
        self.assertEqual(activity.get(key + "name"), ".Probe")
        self.assertEqual(activity.get(key + "permission"), "android.permission.DUMP")
        self.assertEqual(activity.get(key + "exported"), "true")

    def test_synthetic_record(self):
        jdk = Path(os.environ["JAVA_HOME"]) / "bin" if os.environ.get("JAVA_HOME") else Path()
        if not all(shutil.which(str(jdk / tool)) for tool in ("java", "javac")):
            self.skipTest("requires a host JDK")
        host_tests(jdk)
