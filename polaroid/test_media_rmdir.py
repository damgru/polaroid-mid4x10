"""Exercise the QEMU Downloads test with real directories and a fake index."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


STUB = r"""
id() { echo 2000; }
getenforce() { echo Enforcing; }
getprop() {
    case "$1" in
        ro.product.device) echo mid4x10 ;;
        ro.build.version.sdk) echo 37 ;;
        sys.boot_completed) echo 1 ;;
        *) exit 99 ;;
    esac
}
am() { echo 0; }
grep() { [ "$scenario" != unmounted ]; }
sleep() { :; }
content() {
    [ "$1" = query ] && [ "$7" = "_data='$dir'" ] || {
        [ "$1" = query ] && [ "$7" = "_data='$peer'" ] || exit 99
    }
    if [ "$7" = "_data='$dir'" ]; then target=$dir; else target=$peer; fi
    if [ ! -e "$target" ]; then
        case "$scenario" in
            stale) echo 'Row: 0 _id=42' ;;
            error) echo 'Provider unavailable' ;;
            pending) echo 'No result found.'; return 1 ;;
            *) echo 'No result found.' ;;
        esac
    elif [ "$scenario" = duplicate ]; then
        printf 'Row: 0 _id=42\nRow: 1 _id=43\n'
    elif [ "$scenario" = lost ] && [ "$target" = "$peer" ] && [ ! -e "$dir" ]; then
        echo 'No result found.'
    elif [ "$scenario" = missing ] && [ "$round" = 2 ]; then
        echo 'No result found.'
    else
        echo 'Row: 0 _id=42'
    fi
}
"""


class RemovalTest(unittest.TestCase):
    def test_guest_requires_positive_and_negative_controls(self):
        script = Path(__file__).with_name("ram").joinpath("media_rmdir.sh").read_text()
        script = script.replace("base=/storage/emulated/0/Download", "base=.")
        self.assertNotIn("/storage/emulated/0/", script)
        for scenario in ("ok", "stale", "error", "pending", "lost", "missing", "duplicate", "unmounted"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as tmp:
                result = subprocess.run(
                    ["sh", "-c", STUB + script], cwd=tmp, capture_output=True,
                    env=dict(os.environ, scenario=scenario, BOOTCLASSPATH="a", DEX2OATBOOTCLASSPATH="b"))
                self.assertEqual(result.returncode == 0, scenario == "ok", result)
                self.assertEqual(b"MID4X10-rmdir-pass" in result.stdout, scenario == "ok")
                if scenario == "ok":
                    self.assertEqual(result.stdout.count(b"MID4X10-rmdir-removed"), 2)
                    self.assertFalse(list(Path(tmp).iterdir()))
                if scenario == "stale":
                    self.assertIn(b"MID4X10-rmdir-stale", result.stdout)
