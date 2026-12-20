import unittest

from accept_camera import check


REAR = "== Camera HAL device device@3.7/internal/0 (v3.7) static information: ==\n    Facing: Back\n"
FRONT = REAR.replace("/0 ", "/1 ").replace("Back", "Front")


class AcceptCameraTest(unittest.TestCase):
    def test_distinct_cameras(self):
        self.assertTrue(all(check(lambda _: REAR + FRONT).values()))
        self.assertTrue(check(lambda _: REAR)["camera_rear_enumerated"])
        self.assertTrue(check(lambda _: FRONT)["camera_front_enumerated"])

    def test_missing_conflicting_or_external(self):
        for value in (None, "", FRONT, REAR, REAR + FRONT.replace("/1 ", "/0 "),
                      REAR + FRONT.replace("/internal/", "/external/"),
                      REAR + "    Facing: Front\n" + FRONT, "    Facing: Front\n" + REAR,
                      REAR + FRONT + FRONT):
            self.assertFalse(check(lambda _: value)["camera_distinct_front_rear"])
