"""Regression cases for mixed Android 17 service artifacts."""
import io
import os
from pathlib import Path
import struct
import unittest
from unittest.mock import patch
import zipfile
import zlib

from android.build_apex_preopt import read_ext4
from check_service_preopt import JAR, OAT, check, verify


def fixture(location=JAR):
    primary = location == JAR
    jar = io.BytesIO()
    header = b"oat\n275\0ABCD" + bytes(4) + struct.pack("<II", 3, 2)
    ode = b"\x7fELF\x01\x01" + bytes(10) + b"\x03\0\x28\0" + header
    ode += b"\0bootclasspath-checksums\0boot\0compilation-reason\0prebuilt\0compiler-filter\0"
    ode += b"speed-profile" if primary else b"verify"
    ode += b"\0classpath\0PCL[/system/framework/services.jar*1234]\0"
    vde = b"vdex027\0" + struct.pack("<4I", 4, 0, 60, 8) + bytes(36)
    art = b"art\n119\0" + bytes(20) + b"ABCD"
    expected = 1
    with zipfile.ZipFile(jar, "w") as archive:
        for i, name in enumerate(("classes.dex", "classes2.dex")):
            dex = b"dex\n039\0" + bytes([i + 1]) * 32
            archive.writestr(name, dex)
            expected ^= zlib.crc32(dex)
            crc = struct.pack("<I", zlib.crc32(dex))
            path = (location + ("!" + name if i else "")).encode()
            ode += struct.pack("<I", len(path)) + path + dex[:8] + crc + dex[12:32]
            vde += crc
    return (location, jar.getvalue(), ode, vde, art, "boot", None if primary else 1234), expected


class ServicePreoptTest(unittest.TestCase):
    def test_multidex(self):
        args, expected = fixture()
        self.assertEqual(verify(*args), expected)
        location, jar, ode, vde, art, boot, _ = args
        for bad in (ode[:-1], ode.replace(b"classes2.dex", b"classes3.dex"),
                    ode.replace(b"speed-profile", b"verify"), ode.replace(b"ABCD", b"ABCE"),
                    ode.replace(b"boot\0", b"old\0")):
            with self.assertRaises(ValueError):
                verify(location, jar, bad, vde, art, boot)
        for bad in (vde[:-1], vde[:60] + vde[64:] + vde[60:64]):
            with self.assertRaises(ValueError):
                verify(location, jar, ode, bad, art, boot)

    def test_dependent(self):
        args, expected = fixture("/apex/com.android.art/javalib/service-art.jar")
        self.assertEqual(verify(*args), expected)
        location, jar, ode, vde, art, boot, parent = args
        with self.assertRaises(ValueError):
            verify(location, jar, ode, vde, art, boot, parent + 1)
        with self.assertRaises(ValueError):
            verify(location, jar, ode, vde, b"", boot, parent)
        for context in (b"other.jar*1234", b"services.jar*12345",
                        b"services.jar*1234:/system/framework/services.jar*1234"):
            with self.assertRaises(ValueError):
                verify(location, jar, ode.replace(b"services.jar*1234", context), vde, art, boot, parent)

    @unittest.skipUnless(os.getenv("DW_SERVICES_BASE") and os.getenv("DW_SERVICES_TRIAL"),
                         "requires two private raw guest images")
    def test_distinct_service_builds(self):
        source = Path(os.environ["DW_SERVICES_BASE"])
        trial = Path(os.environ["DW_SERVICES_TRIAL"])
        self.assertNotEqual(check(source), check(trial))
        stale = OAT + "apex@com.android.adservices@javalib@service-adservices.jar@classes.odex"
        for current, previous in ((trial, source), (source, trial)):
            def mixed(image, path, fds=()):
                return read_ext4(previous if path == stale else image, path, fds)
            with patch("check_service_preopt.read_ext4", side_effect=mixed):
                with self.assertRaisesRegex(ValueError, "stale services.jar context"):
                    check(current)
