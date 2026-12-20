"""Require separate service, path and filesystem observations."""
import unittest

from accept_storage import DIRECTORY, FILESYSTEM, MOUNT, check


ROW = ("  VolumeInfo{emulated;0}:\r\n    type=EMULATED diskId=null partGuid= "
       "mountFlags=PRIMARY|VISIBLE_FOR_WRITE mountUserId=0 state=MOUNTED ")
GOOD = {MOUNT: ROW, DIRECTORY: "directory", FILESYSTEM: "65735546"}


class StorageTest(unittest.TestCase):
    def test_primary(self):
        for row in (ROW, ROW.replace("PRIMARY|VISIBLE_FOR_WRITE", "VISIBLE_FOR_WRITE|PRIMARY")):
            result = check({**GOOD, MOUNT: row}.get)
            self.assertEqual(len(result), 3)
            self.assertTrue(all(result.values()))

    def test_unavailable_or_ambiguous(self):
        for line in (None, "", ROW.splitlines()[0], ROW.replace("MOUNTED", "MOUNTED_READ_ONLY"),
                     ROW.replace("MOUNTED", "UNMOUNTED"), ROW.replace("emulated;0", "emulated;10"),
                     ROW.replace("EMULATED", "PRIVATE"), ROW.replace("UserId=0", "UserId=1"),
                     ROW.replace("PRIMARY", "NOT_PRIMARY"), ROW.replace("|VISIBLE_FOR_WRITE", ""),
                     ROW + " state=MOUNTED", ROW + "\n" + ROW):
            with self.subTest(line=line):
                result = check({**GOOD, MOUNT: line}.get)
                self.assertFalse(result["storage_primary_mounted"])
                self.assertTrue(result["storage_primary_directory"])
                self.assertTrue(result["storage_primary_fuse"])

    def test_underlying_directory_is_insufficient(self):
        for command, output in ((DIRECTORY, "regular file"), (DIRECTORY, None),
                                (FILESYSTEM, "ef53"), (FILESYSTEM, None)):
            result = check({**GOOD, command: output}.get)
            self.assertTrue(result["storage_primary_mounted"])
            self.assertEqual(sum(result.values()), 2)
        self.assertFalse(any(check({}.get).values()))
