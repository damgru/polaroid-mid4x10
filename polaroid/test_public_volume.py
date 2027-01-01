"""Simulate the Android shell and vold. No host block device or Android tools."""
from pathlib import Path
import subprocess
import tempfile
import unittest

PROBE = (Path(__file__).parent / "ram/public_probe.sh").read_text()
MOCK = r"""
id() { echo 2000; }
am() { echo 0; }
getenforce() { echo Enforcing; }
getprop() {
    case "$1" in
        ro.boot.mid4x10_lab) echo public-loop ;;
        ro.product.vendor.device) echo mid4x10 ;;
        ro.build.type) echo userdebug ;;
        ro.build.version.sdk) echo 37 ;;
        sys.boot_completed) echo 1 ;;
        persist.sys.virtual_disk) echo false ;;
        *) exit 99 ;;
    esac
}
sleep() { :; }
sync() { :; }
timeout() {
    shift
    [ "$1" = sm ] || exit 99
    shift
    echo "$*" >> calls
    case "$*" in
        "set-virtual-disk true") touch created ;;
        "set-virtual-disk false") rm -f created state ;;
        list-disks*)
            if [ -f created ]; then echo disk:7,48; else :; fi ;;
        "partition disk:7,48 public") echo mounted > state ;;
        "unmount public:7,49") echo unmounted > state ;;
        "mount public:7,49") echo mounted > state; touch again ;;
        "list-volumes public")
            if [ -f state ]; then
                echo "public:7,49 $(cat state) ABEF-0123"
            fi ;;
        *) exit 99 ;;
    esac
}
dumpsys() {
    printf 'Disks:\n  DiskInfo{disk:7,48}:\n    flags=ADOPTABLE|SD size=536870912 label=Virtual \n    sysPath=/sys/virtual \n\nVolumes:\n'
}
"""


class PublicVolumeTest(unittest.TestCase):
    def simulate(self, old=None, new=None):
        mock = MOCK
        if old is not None:
            self.assertIn(old, mock)
            mock = mock.replace(old, new)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ABEF-0123").mkdir()
            # Run only the shell functions above, with a private stand-in for FUSE.
            script = mock + PROBE.replace("/storage/", "./")
            result = subprocess.run(["bash", "-c", script], cwd=root, capture_output=True,
                                    env={"PATH": "/usr/bin:/bin"}, text=True, timeout=5)
            calls = (root / "calls").read_text() if (root / "calls").exists() else ""
            self.assertNotIn("ABEF", result.stdout)
            self.assertFalse((root / "created").exists())
            if not result.returncode:
                self.assertEqual(list((root / "ABEF-0123").iterdir()), [])
            return result, calls

    def test_round_trip(self):
        result, calls = self.simulate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls.count("partition "), 1)
        self.assertIn("MID4X10-public-readback", result.stdout)
        self.assertIn("MID4X10-public-detached", result.stdout)

    def test_no_reset_outside_fresh_guest(self):
        for old, new in (("echo public-loop", "echo other"), ("echo userdebug", "echo user"),
                         ("echo 2000", "echo 0"), ("echo Enforcing", "echo Permissive"),
                         ("echo false", "echo true"), ("else :;", "else echo disk:179,0;"),
                         ("else :;", "else return 1;")):
            with self.subTest(new=new):
                result, calls = self.simulate(old, new)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("set-virtual-disk", calls)

    def test_no_partition_on_ambiguous_or_other_media(self):
        for old, new in (("disk:7,48", "disk:179,0"), ("disk:7,48", "disk:7,49"),
                         ("disk:7,48", "disk:7,048"), ("536870912", "536870913"),
                         ("label=Virtual", "label=Other"), ("/sys/virtual", "/sys/mmc"),
                         ("echo disk:7,48", "echo disk:7,48; echo disk:7,56"),
                         ("list-disks*)", '"list-disks adoptable") echo disk:7,56 ;; list-disks*)')):
            with self.subTest(new=new):
                result, calls = self.simulate(old, new)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("partition ", calls)

    def test_disallow_swapped_or_damaged_card(self):
        for mutation in ("printf 'bad' > ABEF-0123/MID4X10.*", "echo unmounted > state",
                         "rm ABEF-0123/MID4X10.*"):
            with self.subTest(mutation=mutation):
                result, calls = self.simulate("touch again", mutation)
                self.assertIn("mount public:7,49", calls)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("MID4X10-public-readback", result.stdout)
        result, _ = self.simulate("ABEF-0123", "$(if [ -f again ]; then echo DEAD-BEEF; else echo ABEF-0123; fi)")
        self.assertNotEqual(result.returncode, 0)
