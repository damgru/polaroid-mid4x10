"""Private radio inputs, Android libmodprobe and first-stage readback."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

import extract_wifi
from ram import system_disk
from ram.sd_card import BOARD


class RadioBootTest(unittest.TestCase):
    def test_wrong_image(self):
        image = bytearray(extract_wifi.SIZE)
        with self.assertRaisesRegex(ValueError, "header"):
            extract_wifi.validate(image)
        struct.pack_into("<HBBHH", image, 0, 0x5301, 0x10, 0, 35, 0)
        with self.assertRaisesRegex(ValueError, "RAM length"):
            extract_wifi.validate(image)
        struct.pack_into("<H", image, 12, len(image) - 32)
        with self.assertRaisesRegex(ValueError, "payload"):
            extract_wifi.validate(image)
        with self.assertRaisesRegex(ValueError, "kernel stream"):
            extract_wifi.extract(image)

    def test_wifi_copy(self):
        def copies():
            return subprocess.check_output(
                ["make", "--no-print-directory", "-s", "-f", "-"], cwd=tmp, text=True,
                input=f"""TARGET_COPY_OUT_VENDOR := system/vendor
include {BOARD.resolve()}/wifi.mk
show:
\t@echo $(PRODUCT_COPY_FILES)
""").split()

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path("vendor/polaroid/mid4x10/rtlwifi")
            target = directory / extract_wifi.NAME
            before = copies()
            self.assertFalse(any("rtlwifi/" in item for item in before))
            (Path(tmp) / directory).mkdir(parents=True)
            (Path(tmp) / target).touch()
            self.assertEqual(copies(), before + [f"{target}:system/vendor/firmware/rtlwifi/{target.name}"])

    def test_required_log(self):
        def loaded(name):
            return b"Loaded kernel module /lib/modules/" + name + b".ko\n"

        lines = [loaded(name) for name in (b"mid4x10_gpio", b"crc-ccitt", b"btrtl",
                                            b"hci_uart", b"libarc4", b"r8723bs")]
        lines += [b"MID4X10: cfg80211 regulatory database lookup passed\n",
                  b"MID4X10: RTL8723BS NIC and VQ0 firmware readback passed\n",
                  loaded(b"mid4x10_radio_test"), b"Switching root"]
        log = b"".join(lines)
        system_disk.verify_radio(log)
        for line in lines:
            with self.assertRaises(ValueError):
                system_disk.verify_radio(log.replace(line, b""))
        for bad in (b"failed to load regulatory.db\n" + log, b"loaded regulatory.db is malformed\n" + log,
                    log.replace(lines[4], b"") + lines[4]):
            with self.assertRaises(ValueError):
                system_disk.verify_radio(bad)

    @unittest.skipUnless(os.getenv("RADIO_PRIVATE") and os.getenv("RADIO_KERNEL"), "requires private radio staging")
    def test_radio_only(self):
        build = Path(os.environ["RADIO_KERNEL"])
        private = Path(os.environ["RADIO_PRIVATE"])
        entries = system_disk.input_modules(build, radio=private)
        files = {path: data for path, mode, data in entries}
        self.assertEqual(len(entries), len(files))
        self.assertFalse(any("test" in path for path in files))
        self.assertEqual(files["lib/modules/modules.load"].splitlines(),
                         [b"mid4x10_gpio.ko", b"hci_uart.ko", b"r8723bs.ko"])
        self.assertIn(b"hci_uart.ko: btrtl.ko crc-ccitt.ko", files["lib/modules/modules.dep"])
        self.assertIn(b"r8723bs.ko: libarc4.ko", files["lib/modules/modules.dep"])
        self.assertEqual(len(files["lib/firmware/rtlwifi/rtl8723bs_nic.bin"]), 32108)
        self.assertEqual(len(files["lib/firmware/rtl_bt/rtl8723bs_config.bin"]), 67)
        self.assertTrue(files["lib/firmware/regulatory.db.p7s"])
        self.assertEqual(system_disk.input_modules(build), [])
