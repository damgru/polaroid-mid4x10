"""Limit QEMU SD queue access to the init.rc tuning knob."""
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
