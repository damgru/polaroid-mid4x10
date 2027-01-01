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


class PublicSdTest(unittest.TestCase):
    DISK = """  DiskInfo{disk:179,8}:
    flags=ADOPTABLE|SD size=15931539456 label=private-label
    sysPath=/sys//devices/platform/10214000.mmc/mmc_host/mmc0/mmc0:1234/block/mmcblk1
"""
    VOLUME = """  VolumeInfo{public:179,9}:
    type=PUBLIC diskId=disk:179,8 partGuid=private-guid mountFlags=VISIBLE_FOR_WRITE mountUserId=0 state=MOUNTED
    fsType=vfat fsUuid=private-id fsLabel=private-label
"""

    def check_rows(self, dump):
        import subprocess
        from accept_storage import SD_ROWS, public_sd

        output = subprocess.check_output(["sh", "-c", SD_ROWS], input=dump, text=True)
        self.assertNotIn("private", output)
        return public_sd(output)

    def test_removable_controller(self):
        dump = self.DISK + self.VOLUME
        self.assertTrue(self.check_rows(dump))
        self.assertTrue(self.check_rows(dump.replace("/sys//", "/sys/").replace("private-guid", "")))
        self.assertTrue(self.check_rows(dump.replace("mmc0", "mmc2")))

    def test_mismatch_and_unavailable(self):
        dump = self.DISK + self.VOLUME
        for old, new in (("10214000", "1021c000"), ("10214000", "10218000"),
                         ("179,", "7,"), ("mmc0:", "mmc2:"), ("|SD", "|USB"),
                         ("diskId=disk:179,8", "diskId=disk:179,0"), ("PUBLIC", "PRIVATE"),
                         ("MOUNTED", "MOUNTED_READ_ONLY"), ("mountUserId=0", "mountUserId=10"),
                         ("VISIBLE_FOR_WRITE", "VISIBLE_FOR_READ")):
            with self.subTest(new=new):
                self.assertFalse(self.check_rows(dump.replace(old, new)))
        for bad in (self.DISK, self.VOLUME, dump + self.DISK, dump + self.VOLUME,
                    dump + self.VOLUME.replace("179,9", "179,10")):
            self.assertFalse(self.check_rows(bad))
