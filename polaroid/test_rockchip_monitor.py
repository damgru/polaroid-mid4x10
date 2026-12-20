"""One ordered virtual monitor boot, including dynamic shared memory."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).parent / "ram"), *sys.path]):
    from rockchip_monitor import verify


LOG = b"""OPTEE UID CAPS SHM PASS
Memory: 987100K/1048576K available
optee: revision 4.9
optee: dynamic shared memory is enabled
optee: initialized driver
early mounts ready
Bionic ARM32: OP-TEE client GP TZ REG_MEM and device.pta session verified
ARM32 KeyMintTa SOFTWARE information verified
ARM32 KeyMintTa shared state survived last session close
ARM32 kmr-wire: four shared memory cases verified
ARM32 kmr-hal earlyBootEnded retained after reconnect
Android child exited cleanly
requesting reboot
reboot: Restarting system
"""


class MonitorTest(unittest.TestCase):
    def test_build_id_optional(self):
        verify(LOG)
        verify(LOG.replace(b"4.9", b"4.9 (12345678)"))
        verify(LOG.replace(b"4.9\n", b"4.9\r\n"))

    def test_reject_incomplete_or_failed_sessions(self):
        for line in LOG.splitlines(keepends=True):
            with self.subTest(line=line), self.assertRaises(ValueError):
                verify(LOG.replace(line, b""))
        state = b"ARM32 KeyMintTa shared state survived last session close\n"
        for bad in (LOG + LOG, LOG + b"OPTEE FAIL", LOG + b"Kernel panic",
                    LOG.replace(b"4.9", b"4.90"), LOG.replace(state, b"") + state,
                    LOG + b"Android child failed"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify(bad)
