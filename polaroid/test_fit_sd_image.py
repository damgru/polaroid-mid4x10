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
from fit_sd_image import BASE, BLOCK, EXTENTS, fit, gpt, inspect, profile, read_at
from recover_boot_regions import FW_BASE, SLOT, STARTS
from sd_guard import geometry


class FitTest(unittest.TestCase):
    def test_compact_userdata(self):
        from ram.sd_card import Layout, MIB, copy_sparse, make_card
        self.assertEqual(profile(1536), (BASE, EXTENTS))
        base, extents = profile(4096)
        self.assertEqual(extents, (90112, 24576, 614400, 4194304, 4939776, 8388608, 13328384, 131072))
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            source = folder / "system"
            source.write_bytes(bytes(4096))
            layout = Layout(*(n * BLOCK for n in EXTENTS[:5]))
            card, _ = make_card(folder, source, layout=layout, data_size=4096 * MIB,
                                metadata=True, compact=True)
            self.assertEqual(card.stat().st_size, base * BLOCK)
            self.assertEqual(geometry(card), extents)
            with card.open("rb") as disk:
                for start, size, label in ((extents[4], extents[5], b"mid4x10-data"),
                                           (extents[6], extents[7], b"mid4x10-meta")):
                    volume = folder / label.decode()
                    with volume.open("xb") as out:
                        out.truncate(size * BLOCK)
                        disk.seek(start * BLOCK)
                        copy_sparse(disk, out, size * BLOCK)
                    subprocess.run(["e2fsck", "-fn", volume], check=True, capture_output=True)
                    with volume.open("rb") as fs:
                        sb = read_at(fs, 2, 1024)
                    self.assertEqual(sb[120:136].rstrip(b"\0"), label)
                    self.assertEqual(int.from_bytes(sb[4:8], "little") * 4096, size * BLOCK)

    def test_large_data_requires_space(self):
        base, _ = profile(4096)
        for sectors in (None, BASE + 1024, base - 1024, base):
            args = argparse.Namespace(store_uboot=None, dw_data_mib=4096, dw_sectors=sectors)
            with self.assertRaisesRegex(ValueError, "userdata needs"):
                board_sd.assemble(args, None)
        with self.assertRaisesRegex(ValueError, "unsupported Android"):
            profile(4097)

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
