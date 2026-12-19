"""Require a successful coldboot before accepting the guest's shutdown."""
import unittest

from ram.second_stage import verify


class SecondStageTest(unittest.TestCase):
    def test_require_init_and_ueventd(self):
        lines = [
            b"init first stage started!", b"First stage mount skipped (recovery mode)",
            b"Loading SELinux policy", b"policy capability functionfs_seclabel=1",
            b"init second stage started!", b"Using system/app isolation under: /sys/fs/cgroup",
            b"[ 1.5] MID4X10-early-init", b"ueventd: ueventd started!",
            b"[ 2.0] MID4X10-coldboot-ready=true",
            b"Received sys.powerctl='reboot' from pid: 1 (/system/bin/init)",
            b"Reboot ending, jumping to kernel", b"reboot: Restarting system",
        ]
        log = b"\n".join(lines)
        verify(log)
        for line in lines:
            with self.subTest(line=line), self.assertRaises(ValueError):
                verify(log.replace(line, b""))
        for error in (b"avc:  denied", b"InitFatalReboot", b"Kernel panic", b"permissive=1",
                      b"Failed to setup cgroups"):
            with self.subTest(error=error), self.assertRaises(ValueError):
                verify(error + b"\n" + log)
