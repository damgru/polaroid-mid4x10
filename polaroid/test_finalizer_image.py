"""Cross-check paired Android 17 ARM boot artifacts from private VM builds."""
import io
import itertools
import os
from pathlib import Path
import unittest
import zipfile

from check_finalizer_image import member, memory_file, read_ext4, verify


def artifacts(root):
    system = root / "target/product/mid4x10/system"
    apex = (system / "apex/com.android.art.apex").read_bytes()
    with memory_file(member(apex, "apex_payload.img", 64 << 20)) as (payload, fds):
        jar = read_ext4(payload, "/javalib/core-libart.jar", fds)
    base = system / "framework/arm/boot-core-libart"
    return (jar, *(base.with_suffix(ext).read_bytes() for ext in (".oat", ".vdex", ".art")))


class FinalizerImageTest(unittest.TestCase):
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
