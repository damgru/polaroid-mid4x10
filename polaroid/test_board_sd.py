"""Validate the guarded Android SD system image and kernel arguments."""
from argparse import Namespace
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import board_sd


UID = "12345678-9abc-4def-8123-456789abcdef"
TOKENS = (
    "console=ttyGS0",
    "rdinit=/init",
    "maxcpus=0",
    "nr_cpus=1",
    "androidboot.hardware=mid4x10",
    f"androidboot.boot_part_uuid={UID}",
    "storagemedia=sd",
)


class BoardSdTest(unittest.TestCase):
    def test_system_rejects_wrong_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "system.raw"
            path.write_bytes(b"not a 2 GiB image")
            with self.assertRaises(ValueError):
                board_sd.check_system(path)

    def test_system_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "target.raw"
            with target.open("xb") as stream:
                stream.truncate(2 << 30)
            link = Path(tmp) / "system.raw"
            link.symlink_to(target)
            with self.assertRaises(ValueError):
                board_sd.check_system(link)

    def test_never_replace_an_output_or_follow_a_link(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(board_sd, "assemble") as assemble:
            image = Path(tmp) / "existing"
            image.write_bytes(b"keep")
            link = Path(tmp) / "dangling"
            link.symlink_to(Path(tmp) / "absent")
            for output in (image, link, Path(board_sd.__file__).parent / "unused.private"):
                with self.subTest(output=output), self.assertRaises(ValueError):
                    board_sd.build(Namespace(output=output))
            assemble.assert_not_called()
            self.assertEqual(image.read_bytes(), b"keep")
            self.assertTrue(link.is_symlink())

    def test_keep_incomplete_image_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "card"
            with patch.object(board_sd, "assemble", side_effect=ValueError("failed replay")):
                with self.assertRaisesRegex(ValueError, "failed replay"):
                    board_sd.build(Namespace(output=output))
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_valid_kernel_arguments(self):
        board_sd.check_args(" ".join(TOKENS), UID)

    def test_kernel_arguments_reject_duplicate_required_keys(self):
        for token in TOKENS:
            with self.subTest(token=token), self.assertRaises(ValueError):
                board_sd.check_args(" ".join((*TOKENS, token)), UID)

    def test_kernel_arguments_reject_wrong_values(self):
        bad = (
            "console=ttyS0",
            "rdinit=/sbin/init",
            "maxcpus=1",
            "nr_cpus=2",
            "androidboot.hardware=other",
            "androidboot.boot_part_uuid=12345678-9abc-4def-8123-456789abcdee",
            "storagemedia=emmc",
        )
        for expected, replacement in zip(TOKENS, bad):
            line = " ".join(TOKENS).replace(expected, replacement)
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                board_sd.check_args(line, UID)

    def test_kernel_arguments_reject_forbidden_overrides(self):
        for token in ("mem=768M", "initrd=0x65bf0000,0x1000", "androidboot.selinux=permissive"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                board_sd.check_args(" ".join((*TOKENS, token)), UID)

    @unittest.skipUnless(os.getenv("BOARD_SYSTEM"), "requires a private 2 GiB system.raw")
    def test_private_system_image(self):
        board_sd.check_system(Path(os.environ["BOARD_SYSTEM"]))


if __name__ == "__main__":
    unittest.main()
