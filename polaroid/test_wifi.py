"""Synthetic Android 17 logcat rows with threadtime and uid."""
import unittest
from check_wifi import analyze, association

CONSOLE = b"""Kernel command line: console=ttyAMA0
init: Loading SELinux policy
init: Loaded kernel module /lib/modules/mac80211_hwsim.ko
init: Parsing file /vendor/etc/init/mid4x10-wifi.rc...
init: ... started service 'wpa_supplicant' has pid 904
"""
STAMP = b"12-19 20:57:26.942098  "
ROWS = b"""root 357 357 I Zygote  : System server process 680 has been created
1000 680 680 I SupplicantStaIfaceHal: Initializing SupplicantStaIfaceHal using AIDL Vendor implementation.
1000 680 680 I Nl80211Native: useWificond: false
1000 680 721 I Nl80211Native: Initialization status: true
1000 680 721 I WifiNative: Vendor Hal not supported, ignoring createStaIface.
1000 680 721 I WifiNative: Interface state changed on Iface:{Name=wlan0,Id=2,Type=STA_SCAN}, isUp=true
1000 680 721 I WifiNative: Successfully setup Iface:{Name=wlan0,Id=2,Type=STA_SCAN}
1000 680 721 I WifiNative: Successfully switched to connectivity mode on iface=Iface:{Name=wlan0,Id=2,Type=STA_CONNECTIVITY}
"""
LOG = b"".join(STAMP + row for row in ROWS.splitlines(True))


class Checks(unittest.TestCase):
    def test_sta_not_associated(self):
        self.assertTrue(all(analyze(CONSOLE, LOG).values()))
        self.assertFalse(association(CONSOLE, LOG))

    def test_reject_incomplete_boot_and_late_failure(self):
        for suffix in (b"Kernel command line:", b"permissive=1", b"Kernel panic"):
            self.assertFalse(all(analyze(CONSOLE + suffix, LOG).values()))
        failure = STAMP + b"1000 680 721 I Nl80211Native: Initialization status: false"
        self.assertFalse(all(analyze(CONSOLE, LOG + failure).values()))

    def test_missing(self):
        for row in LOG.splitlines(True):
            with self.subTest(row=row):
                self.assertFalse(all(analyze(CONSOLE, LOG.replace(row, b"")).values()))

    def test_stale(self):
        for old, new in [(b"680 721", b"777 721"), (b"Id=2,Type=STA_CONNECTIVITY", b"Id=3,Type=STA_CONNECTIVITY"),
                         (b"wlan0", b"wlan1"), (b"isUp=true", b"isUp=false")]:
            self.assertFalse(all(analyze(CONSOLE, LOG.replace(old, new)).values()))
        self.assertFalse(all(analyze(CONSOLE + b"init: Service 'wpa_supplicant' (pid 904) exited", LOG).values()))
        self.assertFalse(all(analyze(CONSOLE, LOG + STAMP + b"1000 680 721 I WifiNative: Successfully torn down Iface:{Name=wlan0,Id=2,Type=STA_CONNECTIVITY}").values()))

    def test_link(self):
        event = STAMP + b"wifi 904 904 I wpa_supplicant: wlan0: CTRL-EVENT-CONNECTED - Connection to example completed\n"
        self.assertTrue(association(CONSOLE, LOG + event))
        self.assertFalse(association(CONSOLE, LOG + event.replace(b"904", b"906")))
        self.assertFalse(association(CONSOLE, LOG + event + event.replace(b"CONNECTED", b"DISCONNECTED")))
