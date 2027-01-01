"""Host tests for the physical tablet evidence boundary."""
from contextlib import redirect_stdout
import io
import subprocess
import unittest
from unittest.mock import patch

from accept_device import adb_output, inspect, main, usb_transport


USB = "example device usb:1-1 product:polaroid_mid4x10 transport_id:5"
PROPS = {
    "getprop ro.product.model": "MIDB147PCE51.112",
    "getprop ro.product.device": "mid4x10",
    "getprop ro.product.cpu.abi": "armeabi-v7a",
    "getprop ro.build.version.release": "17",
    "getprop ro.build.version.sdk": "37",
    "getprop sys.boot_completed": "1",
}


class DeviceTest(unittest.TestCase):
    def test_only_unique_authorized_usb(self):
        network = "emulator-5554 device product:mid4x10 transport_id:8"
        self.assertEqual(usb_transport(network + "\n" + USB), "5")
        for bad in (None, "", network, USB + "\n" + USB, USB.replace("device", "offline"),
                    USB.replace("device", "unauthorized"), USB.replace("transport_id:5", ""),
                    USB.replace("transport_id:5", "transport_id:0")):
            self.assertIsNone(usb_transport(bad))

    def test_wrong_targets_and_incomplete_boot_stop_before_features(self):
        for command, replacement in zip(PROPS, ("MID4X10 QEMU test", "other", "x86", "16", "36", "0")):
            calls = []

            def run(key):
                calls.append(key)
                return replacement if key == command else PROPS[key]

            self.assertFalse(all(inspect(run).values()))
            self.assertEqual(calls[-1], command)

    def test_failure_is_not_raw_output(self):
        with patch("accept_device.adb_output", side_effect=[USB, "private example"]) as adb, \
                patch("sys.argv", ["accept_device"]), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(), 2)
            adb.assert_called_with("adb", "-t", "5", "shell", "getprop ro.product.model")
            self.assertNotIn("example", out.getvalue())

    def test_unavailable_adb(self):
        for error in (OSError(), subprocess.TimeoutExpired("adb", 25)):
            with patch("subprocess.run", side_effect=error):
                self.assertIsNone(adb_output("adb", "devices"))

    def test_no_service_data_is_not_success(self):
        results = inspect(PROPS.get)
        self.assertTrue(results["board_boot_completed"])
        for prefix in ("apps_", "display_", "radio_", "camera_", "audio_", "power_", "sensor_", "storage_", "keys_"):
            subset = [value for key, value in results.items() if key.startswith(prefix)]
            self.assertTrue(subset)
            self.assertFalse(any(subset))
        self.assertFalse(results["board_selinux"])
        self.assertFalse(results["board_adb_auth"])

    def test_public_card_requires_explicit_request_and_target(self):
        from accept_storage import SD_MOUNT
        calls = []

        def run(command):
            calls.append(command)
            return PROPS.get(command)

        key = "storage_public_sd_mounted"
        self.assertNotIn(key, inspect(run))
        self.assertNotIn(SD_MOUNT, calls)
        self.assertFalse(inspect(run, public_sd=True)[key])
        self.assertEqual(calls.count(SD_MOUNT), 1)
        self.assertNotIn(key, inspect(lambda _: None, public_sd=True))
