"""Private VM pin budget and PinnerService snapshot regression checks."""
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock
import xml.etree.ElementTree as ET

from check_audio_pins import END, LIBS, PROBE, START, check_overlay, check_snapshot, expected


class PinTest(unittest.TestCase):
    def test_patch_and_resource_delta(self):
        android = Path(__file__).parent / "android"
        base = android / "mid4x10/overlay/frameworks/base/core/res/res/values/config.xml"
        patch = android / "mid4x10-vm-pin-audio.patch"
        xml = subprocess.check_output(["patch", "--batch", "-s", "-o", "-", base, patch])
        root = ET.fromstring(xml)
        array, = root.findall("string-array[@name='config_defaultPinnerServiceFiles']")
        self.assertEqual([item.text for item in array], list(LIBS))
        prefix = b"    resource 0x01070051 array/config_defaultPinnerServiceFiles\n"
        old = prefix + b"      () (array) size=0\n        []\n"
        new = prefix + b"      () (array) size=3\n        " + json.dumps(LIBS).encode() + b"\n"
        check_overlay(old, new)
        for bad in (old, new + b"extra", new.replace(b"libaudio", b"libother"), new + new):
            with self.assertRaises(ValueError):
                check_overlay(old, bad)

    def test_memory_limit(self):
        fs = Mock()
        fs.regular.side_effect = [553616, 482676, 277604]
        self.assertEqual(list(expected(fs).values()), [557056, 483328, 278528])
        fs.regular.side_effect = [524288, 524288, 524289]
        with self.assertRaises(ValueError):
            expected(fs)

    def test_live_snapshot(self):
        sizes = dict.fromkeys(LIBS, 4096)
        rows = [f"  {path} pinned: 4096 bytes (0.00 MB) pinlist:false".encode() for path in LIBS]
        summary = b"Total Pinned = 12288 (0.01 MB) [Main=12288 (0.01 MB), Dependencies=0 (0.00 MB)]"
        group = b"\r\n".join([b"Group:system", *rows, summary])
        log = b"\r\n".join([PROBE, START, group, END, b""])
        self.assertEqual(check_snapshot(log, sizes), 12288)
        for bad in (log + log, log.replace(rows[0], rows[2]), log.replace(b"4096", b"1"),
                    log.replace(b"12288", b"12289"), log.replace(b"pinlist:false", b"pinlist:true"),
                    log.replace(b"Group:system", b"Group:home"), log.replace(END, b""),
                    log.replace(rows[1], rows[1] + b"\n  /extra pinned: 4096 bytes (0.00 MB) pinlist:false")):
            with self.assertRaises(ValueError):
                check_snapshot(bad, sizes)
