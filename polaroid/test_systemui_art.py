"""Reject mixed Android 17 lockscreen builds before booting a virtual card."""
import io
import os
from pathlib import Path
import struct
import unittest
from unittest.mock import patch
import zipfile
import zlib

from audit_image import Ext4
from check_systemui_art import APK, NAMES, OAT, check, verify_pair


def fixture(names=NAMES):
    data = io.BytesIO()
    elf = bytearray(32)
    elf[:6] = b"\x7fELF\x01\x01"
    elf[16:20] = b"\x03\0\x28\0"
    elf += b"oat\n275\0" + bytes(8) + struct.pack("<II", 3, 3)
    vdex = bytearray(b"vdex027\0" + struct.pack("<4I", 4, 0, 60, 12) + bytes(36))
    with zipfile.ZipFile(data, "w") as archive:
        for index, name in enumerate(names):
            dex = b"dex\n039\0" + bytes([index]) * 104
            archive.writestr(name, dex)
            crc = struct.pack("<I", zlib.crc32(dex))
            vdex += crc
            path = (APK + ("!" + name if index else "")).encode()
            elf += struct.pack("<I", len(path)) + path + dex[:8] + crc + dex[12:32]
    return data.getvalue(), elf, vdex


class SystemUIArtTest(unittest.TestCase):
    def test_all_three_locations(self):
        apk, oat, vdex = fixture()
        verify_pair(apk, oat, vdex)
        for i in range(3):
            with self.subTest(index=i):
                stale = vdex.copy()
                stale[60 + 4 * i] ^= 1
                with self.assertRaisesRegex(ValueError, "VDEX mismatch"):
                    verify_pair(apk, oat, stale)
                stale = oat.copy()
                crc = vdex[60 + 4 * i:64 + 4 * i]
                stale[stale.index(b"dex\n039\0" + crc) + 12] ^= 1
                with self.assertRaisesRegex(ValueError, "ODEX mismatch"):
                    verify_pair(apk, stale, vdex)

    def test_missing_extra_or_gapped_dex(self):
        for names in (NAMES[:2], (*NAMES, "classes4.dex"), (*NAMES[:2], "classes4.dex")):
            apk, _, _ = fixture(names)
            _, oat, vdex = fixture()
            with self.assertRaisesRegex(ValueError, "DEX set"):
                verify_pair(apk, oat, vdex)

    def test_ambiguous_or_truncated_metadata(self):
        apk, oat, vdex = fixture()
        for bad, other in ((oat + oat[56:], vdex), (oat[:48], vdex), (oat, vdex[:71])):
            with self.assertRaises(ValueError):
                verify_pair(apk, bad, other)

    @unittest.skipUnless(os.getenv("UI_CONTROL") and os.getenv("UI_PRIORITY"),
                         "needs private control and priority VM systems with the same APK")
    def test_mixed_boot_images(self):
        control, trial = (Ext4(Path(os.environ[key])) for key in ("UI_CONTROL", "UI_PRIORITY"))
        expected = control.contents(APK, limit=64 << 20)
        check(control, expected)
        check(trial, expected)
        with self.assertRaisesRegex(ValueError, "different SystemUI"):
            check(trial, b"wrong")
        with patch("check_systemui_art.rebuild", return_value=(b"stale", b"pair")):
            with self.assertRaisesRegex(ValueError, "different rebuilt"):
                check(trial, expected, product=Path("."))
        read = trial.contents
        with patch.object(trial, "contents", side_effect=lambda path, **kw:
                          (control.contents if path == OAT else read)(path, **kw)):
            with self.assertRaisesRegex(ValueError, "stale SystemUI"):
                check(trial, expected)
