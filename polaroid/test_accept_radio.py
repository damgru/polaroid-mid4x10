import unittest

from accept_radio import check


WIFI = 'cmd wifi status | grep -E "^Wifi is (enabled|disabled)$"'
BLUETOOTH = "dumpsys -t 10 bluetooth_manager | grep -E '^  State:'"
ADDRESS = "ip -4 -o addr show dev wlan0"
ROUTE = "ip -4 route show table all dev wlan0"


class AcceptRadioTest(unittest.TestCase):
    def evaluate(self, values):
        def run(command):
            return values.get(command)
        return check(run)

    def test_all_independent_evidence_present(self):
        result = self.evaluate({
            WIFI: "Wifi is enabled\n",
            BLUETOOTH: "  State:         ON\n",
            ADDRESS: "4: wlan0 inet 192.0.2.4/24 scope global wlan0",
            ROUTE: "default via 192.0.2.1 dev wlan0 table 100",
        })
        self.assertTrue(all(result.values()))

    def test_non_wifi_default(self):
        result = self.evaluate({ROUTE: "default via 192.0.2.1 dev eth0 table 102"})
        self.assertFalse(result["radio_wifi_default_route"])

    def test_disabled_states(self):
        result = self.evaluate({
            WIFI: "Wifi is disabled\n",
            BLUETOOTH: "  State: OFF\n",
            ADDRESS: "",
            ROUTE: "",
        })
        self.assertEqual(list(result.values()), [False] * 4)

    def test_misleading_values_are_rejected(self):
        result = self.evaluate({
            WIFI: "Wifi is enabled (SSID: private-network)",
            BLUETOOTH: "  State:         ON\n  State: OFF",
            ADDRESS: "4: wlan0 inet 192.0.2.1/24 scope host wlan0\n"
                     "5: wlan1 inet 198.51.100.2/24 scope global wlan1\n"
                     "6: wlan0 inet not-an-address scope global wlan0",
            ROUTE: "192.0.2.0/24 dev wlan0 table 100",
        })
        self.assertEqual(list(result.values()), [False] * 4)

    def test_ipv6_and_non_global_ipv4_do_not_count(self):
        result = self.evaluate({
            WIFI: None,
            BLUETOOTH: None,
            ADDRESS: "4: wlan0 inet6 2001:db8::1/64 scope global wlan0\n"
                     "4: wlan0 inet 169.254.1.1/16 scope link wlan0",
            ROUTE: None,
        })
        self.assertEqual(list(result.values()), [False] * 4)


if __name__ == "__main__":
    unittest.main()
