"""Check the Polaroid device root and its Android 17 HAL fragments."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

from android.check_product import BOARD_FLAGS
from ram.sd_card import BOARD

FRAGMENTS = """external/minigbm/cros_gralloc/mapper_stablec/mapper.minigbm.xml
external/minigbm/cros_gralloc/aidl/allocator.xml
external/drm_hwcomposer/hwc3/hwc3-drm.xml
hardware/interfaces/audio/aidl/default/android.hardware.audio.service-aidl.xml
hardware/interfaces/bluetooth/aidl/default/bluetooth-service-default.xml
hardware/interfaces/health/aidl/default/android.hardware.health-service.example.xml
external/wpa_supplicant_8/wpa_supplicant/aidl/android.hardware.wifi.supplicant.xml""".splitlines()


class VintfTest(unittest.TestCase):
    def test_device_root(self):
        manifest = ET.parse(BOARD / "manifest.xml").getroot()
        self.assertEqual(manifest.tag, "manifest")
        self.assertEqual(manifest.get("type"), "device")
        self.assertEqual(manifest.get("target-level"), "202604")
        self.assertFalse(manifest.findall("hal"), "service modules must own their declarations")
        self.assertIn("DEVICE_MANIFEST_FILE += " + BOARD_FLAGS["DEVICE_MANIFEST_FILE"],
                      (BOARD / "polaroid_mid4x10.mk").read_text().splitlines())

    @unittest.skipUnless(os.getenv("VINTF_PRODUCT"), "requires AOSP product and host assemble_vintf")
    def test_assemble_device_fragments(self):
        out = Path(os.environ["VINTF_PRODUCT"]).resolve().parents[2]
        sources = [BOARD / "manifest.xml", BOARD / "sensors/sensors.xml",
                   *(out.parent / path for path in FRAGMENTS)]
        with tempfile.TemporaryDirectory() as tmp:
            result = Path(tmp) / "manifest.xml"
            subprocess.run([out / "host/linux-x86/bin/assemble_vintf", "-i",
                            ":".join(map(str, sources)), "-o", result], check=True,
                           env=dict(os.environ, BOARD_SEPOLICY_VERS=BOARD_FLAGS["BOARD_SEPOLICY_VERS"]))
            manifest = ET.parse(result).getroot()
        self.assertEqual(manifest.findtext("sepolicy/version"), "202604")
        self.assertEqual(manifest.get("target-level"), "202604")
        actual = {(hal.findtext("name"), hal.findtext("version", "1"), fq.text)
                  for hal in manifest.findall("hal[@format='aidl']") for fq in hal.findall("fqname")}
        expected = {
            ("audio.core", "4", "IModule/default"), ("audio.effect", "4", "IFactory/default"),
            ("bluetooth", "1", "IBluetoothHci/default"), ("health", "5", "IHealth/default"),
            ("graphics.allocator", "3", "IAllocator/default"),
            ("graphics.composer3", "5", "IComposer/default"),
            ("sensors", "3", "ISensors/default"), ("wifi.supplicant", "5", "ISupplicant/default"),
        }
        for package, version, instance in expected:
            self.assertIn(("android.hardware." + package, version, instance), actual)
        self.assertIn(("mapper", "@5.0/minigbm"),
                      [(h.findtext("name"), h.findtext("fqname"))
                       for h in manifest.findall("hal[@format='native']")])

    @unittest.skipUnless(os.getenv("GRAPHICS_POLICY"), "requires AOSP file contexts and matchpathcon")
    def test_static_odm_contexts_match_platform_paths(self):
        policy = Path(os.environ["GRAPHICS_POLICY"])
        names = ("file_contexts", "hwservice_contexts", "mac_permissions.xml", "property_contexts",
                 "seapp_contexts", "sepolicy.cil", "service_contexts")
        with tempfile.TemporaryDirectory() as work:
            contexts = Path(work) / "file_contexts"
            contexts.write_bytes(b"\n".join(p.read_bytes() for p in
                                 (policy / "plat_file_contexts", policy / "vendor_file_contexts",
                                  BOARD / "sepolicy/vendor/file_contexts")))

            def labels(root):
                paths = [root + "/odm/etc/selinux/odm_" + name for name in names]
                result = subprocess.run(["matchpathcon", "-N", "-n", "-f", contexts, *paths],
                                        check=True, text=True, capture_output=True)
                return result.stdout.splitlines()

            expected = labels("")
            self.assertEqual(len(set(expected)), len(names))
            self.assertNotIn("u:object_r:vendor_file:s0", expected)
            self.assertEqual(labels("/system/vendor"), expected)
