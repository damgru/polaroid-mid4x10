"""Private Rockchip normal-mode SD fixture and failure controls."""
from argparse import Namespace
from io import BytesIO
import os
from pathlib import Path
import tempfile
import unittest

import board_sd
from check_mini_storage import replay, store_uboot
from check_sd_selector import exercise, headers, load
from check_stock import BLOCK
from recover_boot_regions import FW_BASE, STARTS
from sd_idblock import SIZE, build, source, verify, verify_record


class FormatTest(unittest.TestCase):
    def test_requires_uboot(self):
        args = Namespace(selector_record=True, store_uboot=None, sd_idblock=("a", "b"))
        with self.assertRaisesRegex(ValueError, "requires --store-uboot"):
            board_sd.assemble(args, None)

    def test_untrusted_formatter(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "main.cpp").write_text("int main() {}")
            with self.assertRaisesRegex(ValueError, "unexpected vendor source"):
                source(Path(tmp), "main.cpp")

    def test_marker_alone_is_not_a_boot_block(self):
        with self.assertRaisesRegex(ValueError, "ID block"):
            verify(headers()[2].ljust(SIZE, b"\0"))


@unittest.skipUnless(os.getenv("RKDEV_SRC") and os.getenv("MINI_LOADER"), "needs pinned public inputs")
class BlockTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.block = build(Path(os.environ["RKDEV_SRC"]), Path(os.environ["MINI_LOADER"]))

    @unittest.skipUnless(all(os.getenv(k) for k in ("RK_SD_DIAGNOSTIC", "SD_SELECTOR", "RKBIN_INPUTS")),
                         "needs completed private diagnostic and pinned loader inputs")
    def test_final_readback(self):
        path = Path(os.environ["RK_SD_DIAGNOSTIC"])
        self.assertTrue(path.is_file() and not path.is_symlink())
        self.assertEqual(path.stat().st_mode & 0o777, 0o400)
        self.assertEqual(path.stat().st_size, 4 << 30)
        inputs = Path(os.environ["RKBIN_INPUTS"])
        selector = Path(os.environ["SD_SELECTOR"])
        with path.open("rb") as disk:
            disk.seek(64 * BLOCK)
            prefix = disk.read((FW_BASE - 64) * BLOCK)
            self.assertTrue(prefix == self.block.ljust((FW_BASE - 64) * BLOCK, b"\0"))
            disk.seek(STARTS[0] * BLOCK)
            self.assertTrue(disk.read((STARTS[1] - STARTS[0]) * BLOCK) == selector.read_bytes())
            for emmc in (False, True):
                with self.subTest(emmc=emmc):
                    data = replay(inputs, prefix[:2048], emmc=emmc, card=disk, stored=True, transfer=True,
                                  tail=prefix[(8064-64)*BLOCK:(8080-64)*BLOCK])
                    self.assertTrue(data == load(selector))

    def test_mutations(self):
        for offset in (0, 616, 2047, 2048, 6144, SIZE - 1):
            with self.subTest(offset=offset):
                data = bytearray(self.block)
                data[offset] ^= 1
                disk = BytesIO(bytes(64 * BLOCK) + data)
                disk.seek(68 * BLOCK)
                with self.assertRaisesRegex(ValueError, "selector record|ID block"):
                    verify_record(disk, data[:2048])
                self.assertEqual(disk.tell(), 68 * BLOCK)

    @unittest.skipUnless(os.getenv("EMMC_BACKUP"), "needs private eMMC prefix")
    def test_original_geometry_and_payloads(self):
        with (Path(os.environ["EMMC_BACKUP"]) / "mmcblk0.raw").open("rb") as f:
            for sector in range(64, 4161, 1024):
                f.seek(sector * BLOCK)
                original = f.read(SIZE)
                self.assertTrue(original[:BLOCK] == self.block[:BLOCK])
                self.assertTrue(original[2048:] == self.block[2048:])
                self.assertTrue(original[616:620] == bytes(4))
                self.assertTrue(self.block[616:620] == (1).to_bytes(4, "little"))

    @unittest.skipUnless(os.getenv("SD_SELECTOR") and os.getenv("RKBIN_INPUTS"), "needs private loader")
    def test_arm_readers(self):
        selector = Path(os.environ["SD_SELECTOR"])
        inputs = Path(os.environ["RKBIN_INPUTS"])
        payload = load(selector)
        with tempfile.TemporaryFile() as disk:
            disk.truncate(STARTS[1] * BLOCK)
            disk.seek(64 * BLOCK)
            disk.write(headers()[2])
            disk.seek(200 * BLOCK)
            disk.write(b"X")
            with self.assertRaisesRegex(ValueError, "occupied SD boot area"):
                store_uboot(disk, selector, inputs, idblock=self.block)
            disk.seek(200 * BLOCK)
            self.assertEqual(disk.read(1), b"X")
            disk.seek(200 * BLOCK)
            disk.write(b"\0")
            self.assertTrue(store_uboot(disk, selector, inputs, idblock=self.block) == payload)
            disk.seek(64 * BLOCK)
            self.assertTrue(disk.read(SIZE) == self.block)
            self.assertEqual(exercise(payload, self.block[:2048]),
                             ("SD", ["SD"], [("SD", 64, 4)], 1, [b"SDCard Boot."]))
