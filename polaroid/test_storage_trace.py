"""Storage diagnostics must exclude brief logcat duplicates and other users."""
import unittest
from pathlib import Path

from qemu_early import early
from storage_trace import timeline


REQUEST = b"  119.998   123   456 I StorageSessionController: Creating and starting session with id: emulated;0\r\n"
BIND = b"  120.005   123   456 I StorageUserConnection: Binding to the ExternalStorageService for user 0\r\n"
FAIL = b"  140.099   123   456 E StorageManagerService: Failed to mount volume VolumeInfo{emulated;0}:\r\n"


class StorageTraceTest(unittest.TestCase):
    def test_timing(self):
        console = (REQUEST + REQUEST.replace(b";0", b";10") + BIND +
                   b"E/StorageManagerService(  123): Failed to mount volume VolumeInfo{emulated;0}:\r\n" +
                   FAIL + REQUEST.replace(b"119.998", b"145.128") +
                   b"145.200  123   321 I StorageUserConnection: Service: [ComponentInfo{pkg/ExternalStorageServiceImpl}] connected. User [0]\n"
                   b"145.500  789   987 I ExternalStorageServiceImpl: Starting session for id: emulated;0\n"
                   b"145.600  789   986 I FuseDaemonThread: Starting thread for emulated;0 ...\n")
        self.assertEqual(timeline(console), [(0, "request"), (7, "bind"), (20101, "mount-failed"),
                                             (25130, "request"), (25202, "connected"),
                                             (25502, "start"), (25602, "fuse")])

    def test_refuse_unusable_timestamps(self):
        for log in (b"", BIND, REQUEST + FAIL + BIND, REQUEST.replace(b";0", b";10")):
            with self.assertRaises(ValueError):
                timeline(log)

    def test_require_desktop(self):
        with self.assertRaisesRegex(ValueError, "storage trace requires"):
            early(Path("unused"), qemu_storage_trace=True)
