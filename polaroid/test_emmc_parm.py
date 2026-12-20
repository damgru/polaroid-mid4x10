"""Read-only fallback after removing the simulated SD, stopping at header comparison."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from check_sd_parm import emmc_windows, probe
from check_sd_selector import headers, load
from check_stock import read_local
from loader_cmdline import command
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
