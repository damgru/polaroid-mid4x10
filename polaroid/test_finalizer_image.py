"""Cross-check paired Android 17 ARM boot artifacts from private VM builds."""
import io
import itertools
import os
from pathlib import Path
import struct
import unittest
from unittest.mock import Mock, patch
import zipfile

from check_finalizer_image import boot_key, member, memory_file, read_ext4, verify, verify_desktop


def artifacts(root):
    system = root / "target/product/mid4x10/system"
    apex = (system / "apex/com.android.art.apex").read_bytes()
    with memory_file(member(apex, "apex_payload.img", 64 << 20)) as (payload, fds):
        jar = read_ext4(payload, "/javalib/core-libart.jar", fds)
    base = system / "framework/arm/boot-core-libart"
    return (jar, *(base.with_suffix(ext).read_bytes() for ext in (".oat", ".vdex", ".art")))


class FinalizerImageTest(unittest.TestCase):
    def test_desktop_rejects_one_stale_file(self):
        headers = [struct.pack("<8s6I", b"art\n119\0", 0, count, 0, 0, checksum, 0)
                   for count, checksum in ((14, 1), (38, 0xabcdef98))]
        key = boot_key(headers)
        self.assertEqual(key, "i;14/00000001:i;38/abcdef98")
        for bad in (headers[::-1], headers[:1], [headers[0], b""]):
            with self.assertRaises(ValueError):
                boot_key(bad)
        fs = Mock()
        fs.contents.side_effect = headers * 3
        entries = [f"/{n}/100644/0/0/lib@{n}.odex/123/\n".encode() for n in range(1, 153)]
        fs.read.return_value = b"".join(entries)
        good = b"\0bootclasspath-checksums\0" + key.encode() + b"\0"
        with patch("check_finalizer_image.read_ext4", return_value=good) as read:
            verify_desktop(fs)
            read.side_effect = [good] * 151 + [good.replace(b"abcdef98", b"abcdef97")]
            with self.assertRaisesRegex(ValueError, "stale boot classpath"):
                verify_desktop(fs)
            fs.read.return_value = b"".join(entries[:-1])
            with self.assertRaisesRegex(ValueError, "152-file"):
                verify_desktop(fs)

    def test_member_bounds(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("classes.dex", b"sample")
        self.assertEqual(member(data.getvalue(), "classes.dex", 6), b"sample")
        for name, size in (("classes.dex", 5), ("missing", 6)):
            with self.assertRaises(ValueError):
                member(data.getvalue(), name, size)

    @unittest.skipUnless(os.getenv("CONTROL_OUT") and os.getenv("TRIAL_OUT"),
                         "requires paired private Android 17 VM outputs")
    def test_real_assemblies(self):
        builds = [artifacts(Path(os.environ[key])) for key in ("CONTROL_OUT", "TRIAL_OUT")]
        for expected, variant in enumerate(("control", "trial")):
            verify(variant, *builds[expected])
            for indices in itertools.product(range(2), repeat=4):
                if indices == (expected,) * 4:
                    continue
                mixed = [builds[index][slot] for slot, index in enumerate(indices)]
                with self.subTest(variant=variant, selection=indices), self.assertRaises(ValueError):
                    verify(variant, *mixed)
