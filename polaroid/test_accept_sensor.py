import unittest

from accept_sensor import check


ROW = ("0x00000001) STK8312                   | Sensortek       | ver: 1 | type: "
       "android.sensor.accelerometer(1) | perm: n/a | flags: 0x00000000")


class AcceptSensorTest(unittest.TestCase):
    def test_accelerometer(self):
        self.assertTrue(all(check(lambda _: ROW).values()))
        wrong = check(lambda _: ROW.replace("(1)", "(4)"))
        self.assertTrue(wrong["sensor_stk8312_enumerated"])
        self.assertFalse(wrong["sensor_stk8312_accelerometer"])

    def test_missing_duplicate_or_history(self):
        for value in (None, "", ROW.replace("STK8312", "BMI160"), ROW + "\n" + ROW,
                      "last client: STK8312 accelerometer", ROW.replace("Sensortek", "other")):
            self.assertFalse(any(check(lambda _: value).values()))
