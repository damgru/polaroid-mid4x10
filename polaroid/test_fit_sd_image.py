"""Private Rockchip image growth and ARM sector readback."""
import argparse
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import board_sd
from check_sd_selector import checked_loader, exercise
from fit_sd_image import BASE, BLOCK, EXTENTS, fit, gpt, inspect, read_at
from recover_boot_regions import FW_BASE, SLOT, STARTS
from sd_guard import geometry


class FitTest(unittest.TestCase):
    def test_capacity_limits(self):
        for size in (BASE, BASE - 1024, BASE + 1, (32 << 21) + 1024, 8.0):
            with self.assertRaisesRegex(ValueError, "sector count"):
                fit(None, None, size)

    def test_private_files_only(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            out = folder / "out"
            source = folder / "source"
            source.write_bytes(b"fixture")
            with self.assertRaisesRegex(ValueError, "private read-only"):
                fit(source, out, BASE * 2)
            with self.assertRaisesRegex(ValueError, "outside"):
                fit(source, Path(__file__).parent / "unused", BASE * 2)
            out.symlink_to(folder / "absent")
            with self.assertRaisesRegex(ValueError, "already exists"):
                fit(source, out, BASE * 2)
            self.assertFalse(out.exists())

    def test_requires_idblock(self):
        args = argparse.Namespace(store_uboot=None, dw_gib=8, dw_card=True, sd_idblock=None)
        with self.assertRaisesRegex(ValueError, "8 GiB requires"):
            board_sd.assemble(args, None)

    def test_no_silent_recovery_from_corrupt_gpt(self):
        primary, backup = gpt(BASE, bytes(range(16)), bytes(32 * BLOCK))
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / "card"
            for offset, error in ((458, "protective"), (BLOCK + 16, "primary"),
                                  (2 * BLOCK, "primary"), (-BLOCK, "backup"), (-len(backup), "backup")):
                with self.subTest(offset=offset), source.open("w+b") as f:
                    f.write(primary)
                    f.seek(BASE * BLOCK - len(backup))
                    f.write(backup)
                    f.seek(offset % (BASE * BLOCK))
                    value = f.read(1)[0]
                    f.seek(offset % (BASE * BLOCK))
                    f.write(bytes([value ^ 1]))
                    f.flush()
                    with self.assertRaisesRegex(ValueError, error):
                        inspect(source, BASE)

    @unittest.skipUnless(os.getenv("RK_SD_DIAGNOSTIC"), "needs the read-only board diagnostic")
    def test_larger_sdhc_and_stock_reads(self):
        src = Path(os.environ["RK_SD_DIAGNOSTIC"])
        sectors = 15523840
        with tempfile.TemporaryDirectory() as work:
            out = Path(work) / "card"
            fit(src, out, sectors)
            self.assertEqual(out.stat().st_mode & 0o777, 0o400)
            self.assertEqual(inspect(out, sectors), inspect(src, BASE))
            self.assertEqual(geometry(out), EXTENTS)
            self.assertFalse(subprocess.run(["sfdisk", "--verify", out], check=True,
                                            capture_output=True).stderr)
            with src.open("rb") as old, out.open("rb") as disk:
                loader = checked_loader(read_at(disk, STARTS[0], SLOT * 4))
                marker = read_at(disk, 64, 4 * BLOCK)
                checks = [(lba - FW_BASE, read_at(old, lba, size)) for lba, size in
                          ((FW_BASE, 4096), (STARTS[1] + 32, 1536), (EXTENTS[0], 12 << 20),
                           (EXTENTS[2], 4096))]
                from check_sd_parm import selection
                output = io.StringIO()
                with redirect_stdout(output):
                    selection(loader, read_at(old, FW_BASE, 128 * BLOCK), stock=False, sd_disk=disk)
                self.assertIn("physical 15523840, firmware-relative 15515648", output.getvalue())
                for fault in (False, True):
                    selected = exercise(loader, marker, disk=disk, expected=checks, emmc_init_error=fault)
                    self.assertEqual(selected, ("SD", ["SD"], [("SD", 64, 4)], 1, [b"SDCard Boot."]))
