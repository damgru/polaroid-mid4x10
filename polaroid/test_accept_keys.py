"""Never pool input capability bits across unrelated evdev devices."""
import unittest

from accept_keys import INPUT, check


ADC = ('N: Name="adc-keys"\nP: Phys=adc-keys/input0\nH: Handlers=event1 \n'
       'B: KEY=40000000 c0000 0 0 0\n\n')
POWER = ('N: Name="gpio-keys"\nP: Phys=gpio-keys/input0\nH: Handlers=kbd event2 \n'
         'B: KEY=100000 0 0 0\n\n')


class KeysTest(unittest.TestCase):
    def read(self, text):
        return check({INPUT: text}.get)

    def test_registered(self):
        for text in (ADC + POWER, POWER + ADC.replace('"adc-keys"', '"adc_keys"')):
            self.assertTrue(all(self.read(text.replace("\n", "\r\n")).values()))

    def test_wrong_device_or_split_bitmap(self):
        for text in (None, "", ADC.replace("c0000", "80000") + ADC.replace("c0000", "40000"),
                     ADC.replace("40000000", "0"), ADC.replace("40000000", "40000000000"),
                     ADC.replace("event1", "kbd"), ADC.replace("adc-keys/input0", "gpio-keys/input0"),
                     ADC + POWER.replace("event2", "event1"), ADC + ADC,
                     POWER.replace('"gpio-keys"', '"rk29-keypad"').replace("100000", "40008000 1c0000")):
            with self.subTest(text=text):
                self.assertFalse(any(self.read(text).values()))

    def test_independent_results(self):
        self.assertEqual(self.read(POWER), {"keys_volume_and_back": False, "keys_power": True})
        self.assertEqual(self.read(ADC), {"keys_volume_and_back": True, "keys_power": False})
