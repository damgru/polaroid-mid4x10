"""Host-side guards for the dedicated QEMU power key guest."""
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from ram.smoke import power_press, run_guest


class PowerKeyTest(unittest.TestCase):
    def test_isolation(self):
        for other in (dict(system_disk=Path("unused")), dict(touch_once=True),
                      dict(network=True), dict(capture=True), dict(dtb="board")):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, "diskless"):
                run_guest("unused", b"", 512, power_key=True, **other)

    def test_no_pulse_before_ready(self):
        with patch("ram.smoke.unix_socket.socket") as client:
            for cmd, error in (("print('boot failed')", ValueError),
                               ("import time; time.sleep(10)", subprocess.TimeoutExpired)):
                with subprocess.Popen([sys.executable, "-c", cmd], stdout=subprocess.PIPE) as proc:
                    try:
                        with self.assertRaises(error):
                            power_press(proc, "unused", time.monotonic() + 1)
                    finally:
                        proc.kill()
            client.assert_not_called()
