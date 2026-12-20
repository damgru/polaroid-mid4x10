import unittest

from check_sensor_boot import check_sensor_boot


BOOT = b"""Kernel command line: console=ttyAMA0
init: Loading SELinux policy
SELinux:  policy capability memfd_class=1
init: ... started service 'vendor.sensors-mid4x10' has pid 377
servicemanager: Caller(pid=377,uid=1000,sid=u:r:hal_sensors_default:s0) Found android.hardware.sensors.ISensors/default in device VINTF manifest.
servicemanager: Caller(pid=779,uid=1000,sid=u:r:system_server:s0) Found android.hardware.sensors.ISensors/default in device VINTF manifest.
servicemanager: Caller(pid=779,uid=1000,sid=u:r:system_server:s0) Found android.frameworks.sensorservice.ISensorManager/default in framework VINTF manifest.
init: processing action (sys.boot_completed=1)
"""


class SensorBootTest(unittest.TestCase):
    def test_complete_ordered_boot(self):
        check_sensor_boot(BOOT)
        rows = BOOT.splitlines(True)
        for row in rows:
            with self.assertRaises(ValueError):
                check_sensor_boot(BOOT.replace(row, b""))
        for i in range(len(rows) - 1):
            with self.assertRaises(ValueError):
                check_sensor_boot(BOOT.replace(rows[i] + rows[i+1], rows[i+1] + rows[i]))

    def test_deny_or_restart(self):
        for suffix in (BOOT, b"permissive=1", b"avc:  denied scontext=u:r:hal_sensors_default:s0",
                       b"avc: denied tclass=memfd_file", b"avc: denied path=4D6573736167655175657565",
                       b"init: Service 'vendor.sensors-mid4x10' (pid 377) exited",
                       BOOT.splitlines()[3], b"SELinux:  policy capability memfd_class=0"):
            with self.assertRaises(ValueError):
                check_sensor_boot(BOOT + suffix)
        for pid in (b"377", b"779", b"1000"):
            with self.assertRaises(ValueError):
                check_sensor_boot(BOOT.replace(pid, b"999", 1))
