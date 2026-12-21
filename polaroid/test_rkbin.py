"""Only the optional local fixture test invokes the pinned Rockchip host tool."""
import os
from pathlib import Path
import struct
import tempfile
import unittest

from check_rkbin import audit, matches, pinned
from test_miniloader import checksum, package


class VendorTest(unittest.TestCase):
    def test_components(self):
        ref = package()
        trial = ref.copy()
        struct.pack_into("<I", trial, 10, 0x01030000)
        trial[44] = 1
        trial[155] = 1
        trial[164:204] = "rk3126usbplug".encode("utf-16le").ljust(40, b"\0")
        self.assertEqual(matches(ref, checksum(trial)), (True,) * 4)
        for i, start in enumerate((330, 4426, 49482, 53578)):
            damaged = trial.copy()
            damaged[start] ^= 1
            self.assertEqual(matches(ref, checksum(damaged)), tuple(n != i for n in range(4)))
        for offset in (0, 10, 21, 44, 155, 164, 204, 322):
            damaged = trial.copy()
            damaged[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                matches(ref, checksum(damaged))
        trial[-1] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            matches(ref, trial)
        with self.assertRaisesRegex(ValueError, "size"):
            matches(ref, trial[:-1])

    def test_untrusted_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "boot_merger.c").write_bytes(b"int main(void) {return 0;}")
            with self.assertRaisesRegex(ValueError, "unexpected public input"):
                pinned(root, "boot_merger.c")
            (root / "boot_merger.h").symlink_to(root / "boot_merger.c")
            with self.assertRaisesRegex(ValueError, "regular input"):
                pinned(root, "boot_merger.h")

    @unittest.skipUnless(os.getenv("RKBIN_INPUTS") and os.getenv("MINI_LOADER"), "requires vendor inputs")
    def test_release(self):
        audit(Path(os.environ["RKBIN_INPUTS"]), Path(os.environ["MINI_LOADER"]))
