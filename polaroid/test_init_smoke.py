"""Guard against confusing the receiver self-test with an AOSP boot."""
import os
import unittest

from ram.build import archive
from ram.init_smoke import ramdisk, receiver, run_guest, verify
from test_ram_abi import files


class HandoffTest(unittest.TestCase):
    def test_require_complete_ordered_log(self):
        lines = [b"init first stage started!", b"First stage mount skipped (recovery mode)",
                 b"MIDB147PCE51: PID1 received selinux_setup", b"reboot: Restarting system"]
        verify(b"\n".join(lines))
        for i in range(len(lines)):
            with self.assertRaises(ValueError):
                verify(b"\n".join(lines[:i] + lines[i+1:]))
        with self.assertRaises(ValueError):
            verify(b"\n".join(lines[::-1]))
        with self.assertRaises(ValueError):
            verify(b"\n".join(lines + [b"Kernel panic"]))

    @unittest.skipUnless(os.getenv("PROBE_KERNEL"), "set PROBE_KERNEL for ARM guest tests")
    def test_receiver_in_guest(self):
        contents = dict(files(ramdisk(b"first stage")))
        self.assertEqual(contents["init"], b"first stage")
        self.assertEqual(contents["system/bin/recovery"], b"")
        self.assertEqual(contents["system/bin/init"], receiver())
        for arg in ("selinux_setup", "selinux_setupX", "selinux_setup extra", ""):
            with self.subTest(arg=arg):
                log = run_guest(os.environ["PROBE_KERNEL"], archive(contents["system/bin/init"]),
                                512, "rdinit=/init -- " + arg)
                self.assertIn(b"reboot: Restarting system", log)
                self.assertEqual(b"PID1 received selinux_setup" in log, arg == "selinux_setup")
                with self.assertRaises(ValueError):
                    verify(log)
