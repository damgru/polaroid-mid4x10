import os
from pathlib import Path
import subprocess
import unittest
from xml.etree import ElementTree


BOARD = Path(__file__).parent / "android/mid4x10"
PRODUCT = os.getenv("NETWORK_PRODUCT")


class WifiStationTest(unittest.TestCase):
    def test_station_files(self):
        output = subprocess.check_output(
            ["make", "--no-print-directory", "-s", "-f", "-"], cwd=BOARD, text=True,
            input="""TARGET_COPY_OUT_VENDOR := system/vendor
include BoardConfig.mk
include wifi.mk
show:
\t@echo $(BOARD_WPA_SUPPLICANT_DRIVER) $(WIFI_HIDL_UNIFIED_SUPPLICANT_SERVICE_RC_ENTRY)
\t@echo $(PRODUCT_PACKAGES)
\t@echo $(PRODUCT_COPY_FILES)
""")
        flags, packages, files = output.splitlines()
        self.assertEqual(flags, "NL80211 false")
        self.assertEqual(packages, "wpa_supplicant")
        self.assertEqual(set(files.split()), {
            "frameworks/native/data/etc/android.hardware.wifi.xml:system/vendor/etc/permissions/android.hardware.wifi.xml",
            "device/polaroid/mid4x10/mid4x10-wifi.rc:system/vendor/etc/init/mid4x10-wifi.rc",
            "device/polaroid/mid4x10/wpa_supplicant.conf:system/vendor/etc/wifi/wpa_supplicant.conf",
        })
        config = (BOARD / "wpa_supplicant.conf").read_text()
        self.assertNotIn("network=", config)
        self.assertIn("p2p_disabled=1", config.splitlines())
        rc = (BOARD / "mid4x10-wifi.rc").read_text()
        self.assertNotIn("-dd", rc)
        for subdir in ("", "/wpa", "/wpa/sockets"):
            self.assertIn(f"mkdir /data/vendor/wifi{subdir} 0770 wifi wifi", rc)

    @unittest.skipUnless(PRODUCT, "set NETWORK_PRODUCT to the AOSP mid4x10 product output")
    def test_android17_contract(self):
        root = Path(PRODUCT).resolve().parents[3]
        supplicant = root / "external/wpa_supplicant_8/wpa_supplicant"
        manifest = ElementTree.parse(supplicant / "aidl/android.hardware.wifi.supplicant.xml")
        self.assertEqual(manifest.findtext("hal/version"), "5")
        interface = manifest.findtext("hal/name") + "." + manifest.findtext("hal/fqname")
        rc = (BOARD / "mid4x10-wifi.rc").read_text()
        self.assertIn("interface aidl " + interface, rc)
        self.assertIn("service wpa_supplicant /vendor/bin/hw/wpa_supplicant ", rc)
        self.assertIn('"/etc/wifi/wpa_supplicant.conf"', (supplicant / "aidl/supplicant.cpp").read_text())
        bp = (supplicant / "Android.bp").read_text()
        self.assertIn('"-DCONFIG_DRIVER_NL80211"', bp)
        self.assertIn('"android.hardware.wifi.supplicant-V5-ndk"', bp)
        feature = ElementTree.parse(root / "frameworks/native/data/etc/android.hardware.wifi.xml")
        self.assertEqual(feature.find("feature").get("name"), "android.hardware.wifi")
        native = root / "packages/modules/Wifi/service/java/com/android/server/wifi/WifiNative.java"
        self.assertIn('getString("wifi.interface", "wlan0")', native.read_text())
