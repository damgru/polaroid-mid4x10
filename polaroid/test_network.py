import os
from pathlib import Path
import subprocess
import unittest
from xml.etree import ElementTree

from ram.wifi_link import check_link


BOARD = Path(__file__).parent / "android/mid4x10"
PRODUCT = os.getenv("NETWORK_PRODUCT")


class WifiStationTest(unittest.TestCase):
    def test_bidirectional_link(self):
        log = (b"wlan0: AP-ENABLED\nwlan0: AP-STA-CONNECTED\nwlan1: CTRL-EVENT-CONNECTED\n"
               b"RX verified station-to-access-point-8 via 3\n"
               b"RX verified access-point-to-station-8 via 4\n"
               b"Separate network namespaces verified\n"
               b"dnsmasq-dhcp: DHCPDISCOVER(wlan0) simulated\n"
               b"dnsmasq-dhcp: DHCPOFFER(wlan0) 192.0.2.2 simulated\n"
               b"DHCP OFFER 192.0.2.2 from 192.0.2.1 lease 3600s\n"
               b"dnsmasq-dhcp: DHCPREQUEST(wlan0) 192.0.2.2 simulated\n"
               b"dnsmasq-dhcp: DHCPACK(wlan0) 192.0.2.2 simulated\n"
               b"DHCP ACK 192.0.2.2 from 192.0.2.1 lease 3600s\n"
               b"IPv4 UDP verified sta-to-ap from 192.0.2.2:3126\n"
               b"IPv4 UDP verified ap-to-sta from 192.0.2.1:3126\n"
               b"PASS hwsim\nAndroid child exited cleanly\n")
        check_link(log)
        for missing in log.splitlines():
            with self.assertRaises(ValueError):
                check_link(log.replace(missing, b""))
        check_link(log.replace(b"via 3", b"via 4"))
        for bad in (log.replace(b"192.0.2.1", b"192.0.2.2"), log.replace(b":3126", b":31267"),
                    log.replace(b"point-8", b"point-7")):
            with self.assertRaises(ValueError):
                check_link(bad)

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


class BluetoothTest(unittest.TestCase):
    def test_linux_hci_service(self):
        output = subprocess.check_output(
            ["make", "--no-print-directory", "-s", "-f", "-"], cwd=BOARD, text=True,
            input="""TARGET_COPY_OUT_VENDOR := system/vendor
include bluetooth.mk
show:
\t@echo $(PRODUCT_PACKAGES)
\t@echo $(PRODUCT_COPY_FILES)
\t@echo $(PRODUCT_PRODUCT_PROPERTIES)
""")
        service, files, properties = output.splitlines()
        self.assertEqual(service, "android.hardware.bluetooth-service.default")
        self.assertEqual(set(files.split()), {
            "device/polaroid/mid4x10/ueventd.rc:system/vendor/etc/ueventd.rc",
            *(f"frameworks/native/data/etc/{feature}:system/vendor/etc/permissions/{feature}"
              for feature in ("android.hardware.bluetooth.xml", "android.hardware.bluetooth_le.xml")),
        })
        self.assertEqual(set(properties.split()), {
            "bluetooth.profile." + profile + ".enabled=true"
            for profile in ("a2dp.source", "avrcp.target", "gatt", "hid.host", "opp")
        })
        permissions = (BOARD / "ueventd.rc").read_text().splitlines()
        self.assertEqual([line.split() for line in permissions if line.startswith("/dev/rfkill")],
                         [["/dev/rfkill", "0600", "bluetooth", "bluetooth"]])
        self.assertIn("device/polaroid/mid4x10/bluetooth.mk",
                      (BOARD / "polaroid_mid4x10.mk").read_text())

    @unittest.skipUnless(PRODUCT, "set NETWORK_PRODUCT for the Android 17 service contract")
    def test_android_bluetooth_registration(self):
        root = Path(PRODUCT).resolve().parents[3]
        hal = root / "hardware/interfaces/bluetooth/aidl/default"
        manifest = ElementTree.parse(hal / "bluetooth-service-default.xml")
        self.assertEqual(manifest.findtext("hal/fqname"), "IBluetoothHci/default")
        rc = (hal / "bluetooth-service-default.rc").read_text()
        self.assertIn("/vendor/bin/hw/android.hardware.bluetooth-service.default", rc)
        self.assertIn("user bluetooth", rc)
        self.assertIn("NET_ADMIN", rc)
        self.assertIn("import /vendor/etc/ueventd.rc", (root / "system/core/rootdir/ueventd.rc").read_text())
        contexts = (root / "system/sepolicy/private/property_contexts").read_text().splitlines()
        for line in (BOARD / "bluetooth.mk").read_text().splitlines():
            if line.strip().startswith("bluetooth.profile."):
                key = line.strip().split("=")[0]
                self.assertTrue(any(c.startswith(key + " ") and c.endswith("exact bool") for c in contexts), key)
        for feature in ("android.hardware.bluetooth", "android.hardware.bluetooth_le"):
            xml = ElementTree.parse(root / f"frameworks/native/data/etc/{feature}.xml")
            self.assertEqual(xml.find("feature").get("name"), feature)
