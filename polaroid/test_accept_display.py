import unittest

from accept_display import INPUT, SIZE, WINDOW, check, has_touch


PANEL = 'N: Name="silead_ts"\nH: Handlers=event4 \nB: ABS=608000 3\n'
FOCUS = ("  mCurrentFocus=Window{1ac u0 com.android.launcher3/"
         "com.android.launcher3.uioverrides.QuickstepLauncher}\r\n"
         "    mAwake=true mScreenOnEarly=true mScreenOnFully=true\r\n")


class AcceptDisplayTests(unittest.TestCase):
    def test_positive_evidence(self):
        outputs = {SIZE: "Physical size: 1024x600", WINDOW: FOCUS, INPUT: PANEL}
        self.assertTrue(all(check(outputs.get).values()))

    def test_missing_or_negative_evidence(self):
        outputs = {SIZE: "Physical size: 1024x6000", WINDOW: FOCUS.replace("u0", "u1")
                   .replace("Fully=true", "Fully=false")}
        self.assertFalse(any(check(outputs.get).values()))
        self.assertFalse(any(check(lambda _: None).values()))

    def test_touch_requires_one_complete_device(self):
        self.assertTrue(has_touch(PANEL.replace("\n", "\r\n")))
        other = PANEL.replace("silead_ts", "other")
        for changed in ("600000 3", "408000 3", "208000 3", "3", "60800000000003", "invalid"):
            self.assertFalse(has_touch(PANEL.replace("608000 3", changed) + "\n" + other))
        self.assertFalse(has_touch(PANEL.replace("event4", "mouse0")))
        self.assertFalse(has_touch(PANEL.replace("silead_ts", "silead_ts pen")))
