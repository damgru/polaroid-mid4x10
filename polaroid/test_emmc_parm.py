"""Replay stock eMMC fallback and normal boot arguments without executing a partition."""
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from check_fdt_relocation import relocate
from check_sd_parm import emmc_windows, probe, selection
from check_sd_selector import exercise, headers, load
from check_stock import BOOT, RECOVERY, inspect, read_local
from loader_cmdline import command
from ram import sd_card
from recover_boot_regions import BLOCK, FW_BASE
from test_loader_cmdline import record


class EmmcTest(unittest.TestCase):
    def test_physical_windows_and_logical_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parm = record()
            prefix = bytearray(8 << 20)
            for i in range(64, 4161, 1024):
                prefix[i * BLOCK:(i + 4) * BLOCK] = headers()[1]
            for i in range(FW_BASE, 16384, 1024):
                prefix[i * BLOCK:i * BLOCK + 4096] = parm
            (root / "mmcblk0.raw").write_bytes(prefix)
            (root / "sample-0").write_bytes(parm)
            for idx, logical, mib in ((5, 81920, 12), (6, 106496, 32)):
                data = b"ANDROID!".ljust(4096, bytes([idx]))
                (root / f"sample-{logical}").write_bytes(data)
                with (root / f"mmcblk0p{idx}.raw").open("xb") as file:
                    file.write(data)
                    file.truncate(mib << 20)
            windows, refs = emmc_windows(root, root)
            self.assertEqual(set(windows), {64, 8192, 90112, 114688})
            self.assertEqual(windows[8192], parm.ljust(65536, b"\0"))
            self.assertEqual(windows[90112], refs[b"boot"])
            self.assertEqual(windows[114688], refs[b"recovery"])
            self.assertNotEqual(refs[b"boot"], refs[b"recovery"])
            (root / "sample-106496").write_bytes(b"ANDROID!")
            with self.assertRaisesRegex(ValueError, "RockUSB header"):
                emmc_windows(root, root)

    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SELECTOR", "EMMC_BACKUP", "LOADER_SAMPLES")),
                         "requires private samples, U-Boot and Unicorn")
    def test_factory_id_on_sd_selects_update(self):
        code = load(Path(os.environ["SD_SELECTOR"]))
        windows, _ = emmc_windows(Path(os.environ["EMMC_BACKUP"]), Path(os.environ["LOADER_SAMPLES"]))
        # Return the factory ID unchanged for the SD probe only. No backing
        # storage, firmware reads or execution of the selected update path.
        result = exercise(code, windows[64], disk=BytesIO(), expected=())
        self.assertEqual(result, ("SD", ["SD"], [("SD", 64, 4)], 2, [b"SDCard Update."]))

    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SELECTOR", "EMMC_BACKUP", "LOADER_SAMPLES",
                                                    "STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY")),
                         "requires private partition captures, image references, U-Boot and Unicorn")
    def test_fallback_image_readback(self):
        code = load(Path(os.environ["SD_SELECTOR"]))
        captures = Path(os.environ["EMMC_BACKUP"]), Path(os.environ["LOADER_SAMPLES"])
        tree = read_local(Path(os.environ["STOCK_DTB"]), BOOT)
        images = {}
        for name, limit in ((b"boot", BOOT), (b"recovery", RECOVERY)):
            image = read_local(Path(os.environ["STOCK_" + name.decode().upper()]), limit)
            inspect(image, limit, tree)
            images[name] = image
        for transferred, mode in ((None, 0), (1, 2), (4, 1)):
            with self.subTest(transferred=transferred):
                _, state = selection(code, None, emmc=captures, failed_sectors=transferred,
                                     emmc_images=images)
                self.assertEqual(state, (0x00020002, mode))
        for name, image in images.items():
            altered = dict(images)
            altered[name] = image[:-1] + bytes([image[-1] ^ 1])
            with self.subTest(slot=name), self.assertRaisesRegex(ValueError, "eMMC image mismatch"):
                selection(code, None, emmc=captures, emmc_images=altered)

    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SELECTOR", "EMMC_BACKUP", "LOADER_SAMPLES",
                                                    "STOCK_DTB", "STOCK_BOOT", "STOCK_RECOVERY")),
                         "requires private partition captures, image references, U-Boot and Unicorn")
    def test_partition_readback(self):
        """Exercise full ranges in RAM, never build a bootable update card."""
        code = load(Path(os.environ["SD_SELECTOR"]))
        backup = Path(os.environ["EMMC_BACKUP"])
        windows, refs = emmc_windows(backup, Path(os.environ["LOADER_SAMPLES"]))
        tree = read_local(Path(os.environ["STOCK_DTB"]), BOOT)
        disk = BytesIO()
        disk.seek(FW_BASE * BLOCK)
        disk.write(windows[FW_BASE])
        expected = [(0, windows[FW_BASE])]
        for name, idx, logical, capacity in ((b"boot", 5, 81920, BOOT),
                                              (b"recovery", 6, 106496, RECOVERY)):
            raw = read_local(backup / f"mmcblk0p{idx}.raw", capacity)
            self.assertEqual(len(raw), capacity)
            image = read_local(Path(os.environ["STOCK_" + name.decode().upper()]), capacity)
            inspect(image, capacity, tree)
            self.assertTrue(raw.startswith(image) and image.startswith(refs[name]))
            # Independent physical capture positions versus logical loader offsets.
            physical = (90112 if idx == 5 else 114688) * BLOCK
            disk.seek(physical)
            disk.write(raw)
            expected.append((logical, raw))
        blank, _, boot = headers()
        self.assertEqual(exercise(code, boot, disk=disk, expected=expected)[0], "SD")
        with self.assertRaisesRegex(ValueError, "unexpected fallback"):
            exercise(code, blank, disk=disk, expected=expected)
        sector, recovery = expected[-1]
        with self.assertRaisesRegex(ValueError, "SD data mismatch"):
            exercise(code, boot, disk=disk, expected=[(sector - 1, recovery)])
        disk.truncate((sector + FW_BASE) * BLOCK + RECOVERY - BLOCK)
        with self.assertRaisesRegex(ValueError, "short simulated SD read"):
            exercise(code, boot, disk=disk, expected=[(sector, recovery)])

    def assert_emmc_args(self, code, tree, path, expected, line, state, mode):
        self.assertTrue(line == expected)
        self.assertEqual(state, (0x00020002, mode))
        _, _, blob = relocate(code, tree, prepare=lambda _: tree, parameter=line, storage=state)
        path.write_bytes(blob)
        words = subprocess.check_output(["fdtget", "-ts", path, "/chosen", "bootargs"]).split()
        self.assertEqual([w for w in words if w.startswith(b"storagemedia=")], [b"storagemedia=emmc"])
        self.assertIn(b"androidboot.hardware=rk30board", words)

    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SELECTOR", "EMMC_BACKUP", "LOADER_SAMPLES",
                                                    "EARLY_QEMU_BUILD")),
                         "requires private samples, U-Boot, Unicorn and SD test tree")
    @unittest.skipUnless(shutil.which("sfdisk") and shutil.which("mkfs.ext4"), "requires GPT and ext4 tools")
    def test_successful_data_card_read(self):
        code = load(Path(os.environ["SD_SELECTOR"]))
        captures = Path(os.environ["EMMC_BACKUP"]), Path(os.environ["LOADER_SAMPLES"])
        tree = (Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb").read_bytes()
        expected = command(read_local(captures[1] / "sample-0", 4096), original=True)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "system.raw"
            source.write_bytes(bytes(sd_card.MIB))
            card, _ = sd_card.make_card(tmp, source)
            with card.open("rb") as stream:
                stream.seek(BLOCK)
                self.assertEqual(stream.read(8), b"EFI PART")
                stream.seek(64 * BLOCK)
                window = stream.read(4 * BLOCK)
            self.assertEqual(window, bytes(4 * BLOCK))
            line, state = selection(code, None, emmc=captures, gpt_window=window)
            self.assert_emmc_args(code, tree, Path(tmp) / "chosen.dtb", expected, line, state, 0)
            for invalid in (window[:-1], headers()[1], headers()[2]):
                with self.assertRaisesRegex(ValueError, "GPT selector window"):
                    selection(code, None, emmc=captures, gpt_window=invalid)
            with self.assertRaisesRegex(ValueError, "GPT selector window"):
                selection(code, None, emmc=captures, gpt_window=window, failed_sectors=4)

    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SELECTOR", "EMMC_BACKUP", "LOADER_SAMPLES",
                                                    "EARLY_QEMU_BUILD")),
                         "requires private samples, U-Boot, Unicorn and SD test tree")
    def test_fallback_bootargs(self):
        code = load(Path(os.environ["SD_SELECTOR"]))
        captures = Path(os.environ["EMMC_BACKUP"]), Path(os.environ["LOADER_SAMPLES"])
        tree = (Path(os.environ["EARLY_QEMU_BUILD"]) / "rk3126-midb147pce51-sd.dtb").read_bytes()
        expected = command(read_local(captures[1] / "sample-0", 4096), original=True)
        for n in (-1, 5, True):
            with self.assertRaisesRegex(ValueError, "failed SD control"):
                selection(code, None, emmc=captures, failed_sectors=n)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chosen.dtb"
            for n, mode in ((None, 0), (0, 0), (1, 2), (2, 1), (3, 1), (4, 1)):
                with self.subTest(transferred=n):
                    line, state = selection(code, None, emmc=captures, failed_sectors=n)
                    self.assert_emmc_args(code, tree, path, expected, line, state, mode)
        with self.assertRaisesRegex(ValueError, "storage state"):
            relocate(code, tree, prepare=lambda _: tree, parameter=expected, storage=(0x00040000, 2))

    @unittest.skipUnless(all(os.getenv(k) for k in ("SD_SELECTOR", "EMMC_BACKUP", "LOADER_SAMPLES")),
                         "requires private U-Boot, eMMC captures, RockUSB samples and Unicorn")
    def test_private_no_sd(self):
        code = load(Path(os.environ["SD_SELECTOR"]))
        captures = Path(os.environ["EMMC_BACKUP"]), Path(os.environ["LOADER_SAMPLES"])
        expected = command(read_local(captures[1] / "sample-0", 4096), original=True)
        self.assertTrue(probe(code, None, emmc=captures) == expected)
        for kwargs in ({"sectors": bytes(65536)}, {"sectors": None, "stock": False}):
            with self.assertRaisesRegex(ValueError, "absent SD"):
                probe(code, **kwargs, emmc=captures)
        # Keep the loader and media intact. Change only the host's expected bytes.
        windows, refs = emmc_windows(*captures)
        for name, sample in refs.items():
            altered = dict(refs)
            altered[name] = sample[:-1] + bytes([sample[-1] ^ 1])
            with self.subTest(name=name), patch("check_sd_parm.emmc_windows", return_value=(windows, altered)):
                with self.assertRaisesRegex(ValueError, "RockUSB header mismatch"):
                    probe(code, None, emmc=captures)
