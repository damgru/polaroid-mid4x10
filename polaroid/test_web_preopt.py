"""The optional video-probe preopt must not relax the existing desktop profile."""
import os
from pathlib import Path
import unittest

from audit_image import Ext4
from check_finalizer_image import check_image, verify_desktop
from preopt_webprobe import OAT, TARGET, WEB_APK, verify


class WebPreoptTest(unittest.TestCase):
    def test_requires_desktop(self):
        with self.assertRaisesRegex(ValueError, "requires the desktop profile"):
            check_image(None, "trial", web_preopt=True)

    @unittest.skipUnless(os.getenv("WEB_PREOPT_SYSTEM"), "needs the 153-file private ARM VM")
    def test_exact_arm_pair(self):
        fs = Ext4(Path(os.environ["WEB_PREOPT_SYSTEM"]))
        apk = fs.contents(WEB_APK, limit=8 << 20)
        ref = fs.contents(OAT, limit=16 << 20)
        oat = fs.contents(TARGET + ".odex")
        vdex = fs.contents(TARGET + ".vdex")
        verify(apk, ref, oat, vdex)
        with self.assertRaisesRegex(ValueError, "wrong WebProbe VDEX"):
            verify(apk, ref, oat, vdex[:60] + bytes(4) + vdex[64:])
        offset = oat.index(WEB_APK.encode() + b"dex\n") + len(WEB_APK) + 12
        bad = bytearray(oat)
        bad[offset] ^= 1
        with self.assertRaisesRegex(ValueError, "wrong WebProbe ODEX"):
            verify(apk, ref, bytes(bad), vdex)
        with self.assertRaisesRegex(ValueError, "152-file"):
            verify_desktop(fs)
