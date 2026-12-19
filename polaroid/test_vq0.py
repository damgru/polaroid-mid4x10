"""Use synthetic EPATCH records unless a private stock directory is specified."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from ram import rtl_vq0


class Vq0Test(unittest.TestCase):
    def setUp(self):
        self.table = struct.pack("<8s4s5H2I", b"Realtech", b"VER0", 2, 1, 2, 8, 10, 30, 38)
        self.body = b"aaaa....bbbbbb...."
        self.trailer = bytes.fromhex("ff0101005104fd77")
        self.image = self.table + self.body + self.trailer

    def test_select_and_replace_version(self):
        for rom, data in enumerate((b"aaaa", b"bbbbbb")):
            self.assertEqual(rtl_vq0.download(self.image, b"CFG", rom), data + b"VER0CFG")

    def test_invalid_firmware(self):
        for offset, value in ((0, 0), (12, 3), (14, 2), (18, 3), (22, 29), (26, 37),
                              (26, 39), (-7, 9), (-1, 0)):
            corrupt = bytearray(self.image)
            corrupt[offset] = value
            with self.subTest(offset=offset, value=value), self.assertRaises(ValueError):
                rtl_vq0.download(corrupt, b"CFG", 0)
        with self.assertRaises(ValueError):
            rtl_vq0.download(self.image, b"CFG", 2)

    def test_reject_same_size_wrong_bytes_and_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "sample"
            sample.write_bytes(bytes(46236))
            fw = Path(tmp) / "rtl8723bs_VQ0_fw"
            fw.symlink_to(sample)
            with self.assertRaisesRegex(ValueError, "Expected stock"):
                rtl_vq0.files(tmp, 0)
            fw.unlink()
            sample.rename(fw)
            with self.assertRaisesRegex(ValueError, "Unexpected VQ0"):
                rtl_vq0.files(tmp, 0)

    @unittest.skipUnless(os.getenv("VQ0_DIR"), "requires private VQ0 firmware directory")
    def test_local_pair(self):
        for rom, size in enumerate((22071, 24087)):
            entries = rtl_vq0.files(os.environ["VQ0_DIR"], rom)
            files = {path: data for path, mode, data in entries if mode == 0o100400}
            self.assertEqual(len(files["expected.bin"]), size)
            self.assertTrue(files["expected.bin"].endswith(files["vendor/firmware/rtl_bt/rtl8723bs_config.bin"]))
            self.assertEqual(len(files["vendor/firmware/rtl_bt/rtl8723bs_fw.bin"]), 46236)

    @unittest.skipUnless(os.getenv("VQ0_DIR"), "requires private VQ0 firmware directory")
    def test_product_staging(self):
        board = Path(__file__).resolve().parent / "android/mid4x10"
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "vendor/polaroid/mid4x10/rtl_bt"
            package.parent.mkdir(parents=True)
            source = os.environ["VQ0_DIR"]
            rtl_vq0.stage(source, package)
            with self.assertRaises(FileExistsError):
                rtl_vq0.stage(source, package)
            with self.assertRaises(ValueError):
                rtl_vq0.stage(source, board / "rtl_bt")
            copies = subprocess.check_output(
                ["make", "--no-print-directory", "-s", "-f", "-"], cwd=tmp, text=True,
                input=f"""TARGET_COPY_OUT_VENDOR := system/vendor
include {board}/bluetooth.mk
show:
\t@echo $(PRODUCT_COPY_FILES)
""")
            firmware = {item for item in copies.split() if "/firmware/" in item}
            self.assertEqual(firmware, {
                f"vendor/polaroid/mid4x10/rtl_bt/rtl8723bs_VQ0_{part}:"
                f"system/vendor/firmware/rtl_bt/rtl8723bs_{part}.bin"
                for part in ("fw", "config")
            })
            self.assertEqual(rtl_vq0.pair(package), rtl_vq0.pair(source))
