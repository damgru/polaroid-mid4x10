"""Require application OSR and correct Java output, not just VM startup."""
import unittest

from ram.art_smoke import verify


class ArtTest(unittest.TestCase):
    def test_requirements(self):
        log = (b"VM Dalvik CPU armv7l\n"
               b"JIT added (kind=Osr) void ArtProbe.lambda$main$0()\n"
               b"Jumping to void ArtProbe.lambda$main$0()\n"
               b"Explicit concurrent copying GC freed 272B\n"
               b"ART ARM32 worker GC file CRC32 3065539711\n"
               b"VM exit 0\nAndroid child exited cleanly\nreboot: Restarting system\n")
        verify(log)
        for malformed in (log.replace(b"ArtProbe.", b"Library."),
                          log.replace(b"Jumping to", b"Compiling"),
                          log.replace(b"3065539711", b"3065539710"),
                          log.replace(b"VM exit 0", b"VM exit 256"),
                          log + b"MEMBARRIER_CMD_REGISTER_PRIVATE_EXPEDITED failed"):
            with self.assertRaises(ValueError):
                verify(malformed)
