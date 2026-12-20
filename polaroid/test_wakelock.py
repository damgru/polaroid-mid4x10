"""Require positive evidence from the loader and suspend service."""
import unittest

from check_wakelock import check, EXPECTED


class WakelockTest(unittest.TestCase):
    def test_loader(self):
        rows = [b"root 359 359 I BpfLoader-rs: " + msg for msg in EXPECTED]
        rows.append(b"1000 266 275 I android.system.suspend-service: KernelWakelockDuration initialized")
        log = b"\n".join(rows)
        check(log)
        for bad in (log + b"\n" + log, log.replace(b" 359 ", b" 360 ", 1),
                    log + b"\nE BpfLoader-rs: Error when loading /system/etc/bpf/kernelWakelockDuration.bpf",
                    log + b"\nCannot open the KernelWakelockDuration eBPF map",
                    *[log.replace(row, b"") for row in rows]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check(bad)
