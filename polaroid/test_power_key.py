"""Host-side guards for the dedicated QEMU power key guest."""
import os
import re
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


def verify_gpio_events(log):
    """Check a bounded Android getevent -lt -c 4 capture from the DW guest."""
    lines = log.splitlines()
    start, end = b"MID4X10-key-ready", b"MID4X10-key-end"
    if lines.count(start) != 1 or lines.count(end) != 1:
        raise ValueError("missing or duplicate capture boundary")
    capture = lines[lines.index(start) + 1:lines.index(end)]
    devices = [line.split()[-1] for line, name in zip(capture, capture[1:])
               if re.fullmatch(rb"add device [0-9]+: /dev/input/event[0-9]+", line)
               and name.strip() == b'name:     "gpio-keys"']
    if len(devices) != 1:
        raise ValueError("expected one gpio-keys device")
    events, times = [], []
    for line in capture:
        if b"/dev/input/event" not in line or line.startswith(b"add device "):
            continue
        match = re.fullmatch(rb"\[ *([0-9]+)\.([0-9]{6})\] (/dev/input/event[0-9]+): (.*)", line)
        if not match or match[3] != devices[0]:
            raise ValueError("unexpected evdev source")
        times.append(int(match[1]) * 1000000 + int(match[2]))
        events.append(match[4].split())
    sync = [b"EV_SYN", b"SYN_REPORT", b"00000000"]
    if events != [[b"EV_KEY", b"KEY_POWER", b"DOWN"], sync, [b"EV_KEY", b"KEY_POWER", b"UP"], sync]:
        raise ValueError("expected a single power key press and release")
    if not times[0] <= times[1] < times[2] <= times[3]:
        raise ValueError("unexpected power key timestamps")


class DwPowerKeyTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("DW_KEY_LOG"), "requires a DW getevent console")
    def test_guest(self):
        verify_gpio_events(Path(os.environ["DW_KEY_LOG"]).read_bytes())

    def test_device_order_and_timing(self):
        sample = (b"MID4X10-key-ready\r\nadd device 1: /dev/input/event1\r\n"
                  b'  name:     "gpio-keys"\r\n'
                  b"[ 9.900000] /dev/input/event1: EV_KEY KEY_POWER DOWN\r\n"
                  b"[ 9.900000] /dev/input/event1: EV_SYN SYN_REPORT 00000000\r\n"
                  b"[10.000000] /dev/input/event1: EV_KEY KEY_POWER UP\r\n"
                  b"[10.000000] /dev/input/event1: EV_SYN SYN_REPORT 00000000\r\n"
                  b"MID4X10-key-end\r\n")
        verify_gpio_events(sample)
        for old, new in ((b"gpio-keys", b"adc-keys"), (b"event1:", b"event0:"),
                         (b"DOWN", b"UP"), (b"10.000000", b"9.900000"),
                         (b"SYN_REPORT", b"SYN_DROPPED"), (b"KEY_POWER", b"KEY_HOME"),
                         (b"MID4X10-key-end", b"echo MID4X10-key-end")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                verify_gpio_events(sample.replace(old, new))
        with self.assertRaises(ValueError):
            verify_gpio_events(sample * 2)
