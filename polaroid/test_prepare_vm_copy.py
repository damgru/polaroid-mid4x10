"""Exercise private ext4 copy preparation on throwaway host images."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from prepare_vm_copy import prepare, shared


class PrivateCopyTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "base.raw"
        self.output = self.source.with_name("copy.raw")
        with self.source.open("xb") as file:
            file.truncate(16 << 20)
        subprocess.run(["mkfs.ext4", "-q", "-b", "4096", self.source], check=True)

    def test_shared_feature_removed_only_on_copy(self):
        subprocess.run(["debugfs", "-w", "-R", "feature shared_blocks", self.source],
                       capture_output=True, check=True)
        self.assertTrue(shared(self.source))
        before = self.source.read_bytes()
        prepare(self.source, self.output)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertFalse(shared(self.output))
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.source.samefile(self.output))

    def test_no_shared_blocks(self):
        prepare(self.source, self.output)
        self.assertEqual(self.source.read_bytes(), self.output.read_bytes())

    def test_no_replace(self):
        self.output.symlink_to("missing")
        with self.assertRaises(ValueError):
            prepare(self.source, self.output)
        self.assertTrue(self.output.is_symlink())
        with self.assertRaises(ValueError):
            prepare(self.source, self.source)

    def test_failed_unshare_not_published(self):
        with patch("prepare_vm_copy.shared", return_value=True):
            with self.assertRaises(ValueError):
                prepare(self.source, self.output)
        self.assertFalse(self.output.exists())
