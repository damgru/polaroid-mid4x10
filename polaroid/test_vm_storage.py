"""Scope SD statistics and VM queue labels to their respective controllers."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from ram.sd_card import BOARD


class VmStorageTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("GRAPHICS_POLICY"), "requires AOSP file contexts and matchpathcon")
    def test_dynamic_card_address_and_scope(self):
        policy = Path(os.environ["GRAPHICS_POLICY"])
        root = "/sys/devices/platform/3f000000.pcie/pci0000:00/0000:00:01.0/mmc_host/mmc0/mmc0:"
        queue = "/block/mmcblk0/queue/discard_max_bytes"
        paths = [root + addr + queue for addr in ("c6f1", "7064", "0001", "ffff")]
        adjacent = [paths[0].replace(old, new) for old, new in (
            ("c6f1", "c6f10"), ("c6f1", "zzzz"), ("mmcblk0", "mmcblk1"),
            ("01.0", "02.0"), ("discard_max_bytes", "discard_granularity"),
            ("queue/discard_max_bytes", "stat"))]
        stats = paths[0].replace("queue/discard_max_bytes", "stat")
        stats_label = "u:object_r:mid4x10_vm_disk_stat:s0"
        label = "u:object_r:vendor_mid4x10_vm_discard:s0"
        with tempfile.TemporaryDirectory() as work:
            contexts = Path(work) / "file_contexts"
            sources = [policy / "plat_file_contexts", policy / "vendor_file_contexts",
                       BOARD / "sepolicy/vendor/file_contexts"]
            for vm in (False, True):
                if vm:
                    sources.extend([BOARD / "sepolicy/vm/file_contexts",
                                    BOARD / "sepolicy/vm_system_ext/file_contexts"])
                contexts.write_bytes(b"\n".join(p.read_bytes() for p in sources))
                result = subprocess.run(["matchpathcon", "-N", "-n", "-f", contexts, *paths, *adjacent],
                                        check=True, capture_output=True, text=True)
                labels = result.stdout.splitlines()
                self.assertEqual(len(labels), len(paths) + len(adjacent))
                if vm:
                    self.assertEqual(labels[:len(paths)], [label] * len(paths))
                self.assertNotIn(label, labels[len(paths):] if vm else labels)
                self.assertEqual([path for path, actual in zip(paths + adjacent, labels)
                                  if actual == stats_label], [stats] if vm else [])

    def test_sd_permissions(self):
        for folder, domain, name, permissions in (
                ("system_ext", "storaged", "mid4x10_sd_disk_stat", "open read getattr"),
                ("vendor", "init", "vendor_mid4x10_sd_discard", "open write")):
            rules = (BOARD / "sepolicy" / folder / "storage.te").read_text().splitlines()
            self.assertEqual([line for line in rules if line and not line.startswith("#")], [
                f"type {name}, fs_type, sysfs_type;",
                f"allow {domain} {name}:file {{ {permissions} }};",
            ])

    @unittest.skipUnless(os.getenv("GRAPHICS_POLICY"), "requires AOSP file contexts and matchpathcon")
    def test_isolated_dw_mmc(self):
        policy = Path(os.environ["GRAPHICS_POLICY"])
        root = "/sys/devices/platform/10214000.mmc/mmc_host/mmc0/mmc0:"
        with tempfile.TemporaryDirectory() as work:
            contexts = Path(work) / "file_contexts"
            sources = [policy / "plat_file_contexts", policy / "vendor_file_contexts",
                       BOARD / "sepolicy/vendor/file_contexts", BOARD / "sepolicy/system_ext/file_contexts"]
            contexts.write_bytes(b"\n".join(p.read_bytes() for p in sources))
            for suffix, name in (("stat", "mid4x10_sd_disk_stat"),
                                 ("queue/discard_max_bytes", "vendor_mid4x10_sd_discard")):
                paths = [root + addr + "/block/mmcblk0/" + suffix for addr in ("2d84", "7667", "0001", "ffff")]
                adjacent = [paths[0].replace(old, new) for old, new in (
                    ("10214000", "1021c000"), ("10214000", "10218000"), ("10214000.", "10214000x"),
                    ("mmc0", "mmc1"), ("mmcblk0", "mmcblk1"), ("2d84", "2d8"), ("2d84", "2d840"),
                    ("2d84", "xxxx"), (suffix, "mmcblk0p1/stat"), (suffix, "queue/discard_max_hw_bytes"),
                    (suffix, "size"), (suffix, suffix + "_extra"))]
                result = subprocess.run(["matchpathcon", "-N", "-n", "-f", contexts, *paths, *adjacent],
                                        check=True, capture_output=True, text=True)
                labels = result.stdout.splitlines()
                self.assertEqual(len(labels), len(paths) + len(adjacent))
                self.assertEqual(labels[:len(paths)], [f"u:object_r:{name}:s0"] * len(paths))
                self.assertFalse(any("mid4x10_sd_" in label for label in labels[len(paths):]))

    @unittest.skipUnless(os.getenv("DW_SD_POLICY"), "requires compiled SD policy and sepolicy-analyze")
    def test_compiled_sd_access(self):
        def prohibit(pair, permissions):
            rule = f"neverallow {pair}:file {permissions};"
            return subprocess.run(["sepolicy-analyze", os.environ["DW_SD_POLICY"], "neverallow", "-n", rule],
                                  capture_output=True, text=True)

        # A missing type or an unused rule must not pass the write prohibition alone.
        for pair, permissions in (("storaged mid4x10_sd_disk_stat", ("open", "read", "getattr")),
                                  ("init vendor_mid4x10_sd_discard", ("open", "write"))):
            for permission in permissions:
                result = prohibit(pair, permission)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"allow {pair}:file", result.stderr)
        for pair in ("storaged mid4x10_sd_disk_stat", "storaged vendor_mid4x10_sd_discard",
                     "init mid4x10_sd_disk_stat"):
            result = prohibit(pair, "{ write append setattr unlink create }")
            self.assertEqual(result.returncode, 0, result.stderr)
