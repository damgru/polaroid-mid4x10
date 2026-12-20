"""Require positive evidence from the loader and suspend service."""
import unittest

from check_wakelock import check, CPU, DMA, EXPECTED, ITERATOR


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

    def test_accounting(self):
        ordered = [CPU, *EXPECTED[:-1], DMA, ITERATOR, EXPECTED[-1]]
        rows = [b"root 354 354 I BpfLoader-rs: " + msg for msg in ordered]
        rows.append(b"1000 260 266 I android.system.suspend-service: KernelWakelockDuration initialized")
        log = b"\n".join(rows)
        check(log, accounting=True)
        for bad in (log.replace(ITERATOR, b""), log.replace(CPU, b""),
                    log + b"\nE BpfLoader-rs: Error when loading /system/etc/bpf/cputimeinstate/timeInState.bpf",
                    log + b"\nE BpfLoader-rs: Error when loading /system/etc/bpf/dmabuf/dmabufIter.bpf",
                    log.replace(b" 354 ", b" 358 ", 1)):
            check(bad)
            with self.assertRaises(ValueError):
                check(bad, accounting=True)
