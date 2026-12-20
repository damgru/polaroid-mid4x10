"""Synthetic tests for the Android BatteryService acceptance check."""

import unittest

from accept_power import check


GOOD = """Current Battery Service state:
  AC powered: false
  USB powered: true
  present: true
  level: 67
  scale: 100
  voltage: 4127
"""


class AcceptPowerTest(unittest.TestCase):
    def run_output(self, output):
        return check(lambda command: output if command == "dumpsys -t 10 battery" else None)

    def test_usb_and_ac_positive(self):
        self.assertEqual(self.run_output(GOOD), {
            "power_battery_service": True,
            "power_battery_level": True,
            "power_battery_voltage": True,
            "power_external_input": True,
        })
        self.assertTrue(self.run_output(GOOD.replace("USB powered: true", "USB powered: false").replace(
            "AC powered: false", "AC powered: true"))["power_external_input"])

    def test_rejects_override_and_invalid_values(self):
        bad = (
            GOOD.replace("present: true", "present: false"),
            GOOD.replace("scale: 100", "scale: 10"),
            GOOD + "  voltage: 4127\n",
            GOOD.replace("Current Battery Service state:", "Current Battery Service state:\n  (UPDATES STOPPED -- use 'reset' to restart)"),
            GOOD.replace("level: 67", "level: 101"),
            GOOD.replace("voltage: 4127", "voltage: 0"),
            GOOD.replace("USB powered: true", "USB powered: false"),
            GOOD.replace("level: 67", "level: not-a-number"),
            "Current Battery Service state:\n  level: 99\n  voltage: 4100\n",
        )
        for output in bad:
            with self.subTest(output=output):
                result = self.run_output(output)
                self.assertFalse(all(result.values()))

    def test_none(self):
        result = self.run_output(None)
        self.assertEqual(set(result), {"power_battery_service", "power_battery_level",
                                      "power_battery_voltage", "power_external_input"})
        self.assertFalse(any(result.values()))


if __name__ == "__main__":
    unittest.main()
