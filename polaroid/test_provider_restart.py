"""Keep Android and host process control out of the guest script tests."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from check_provider_restart import verify
from test_download_probe import LOG


EVENTS = b"""MID-provider-before=300
100.123 42 43 I am_proc_died: [0,300,com.android.providers.media.module,0,1]
101.000 42 43 I am_proc_bound: [0,400,com.android.providers.media.module]
102.000 400 406 I ExternalStorageServiceImpl: Starting session for id: emulated;0
102.345 400 408 I FuseDaemonThread: Starting thread for emulated;0 ...
MID-provider-after=400
"""
REMOVE = b"MID4X10-download-remove"
PROBE = (Path(__file__).parent / "ram/provider_restart.sh").read_text()
MOCK = """
getprop() {
    case "$1" in
        ro.boot.mid4x10_lab) echo provider-restart ;;
        ro.product.vendor.device) echo mid4x10 ;;
        ro.build.type) echo userdebug ;;
        ro.build.version.sdk) echo 37 ;;
        sys.boot_completed) echo 1 ;;
        *) exit 99 ;;
    esac
}
am() { echo 0; }
id() { echo 2000; }
getenforce() { echo Enforcing; }
pidof() {
    if [ -f removed ]; then echo 400
    elif [ -f requested ]; then echo 400
    else echo 300; fi
}
cmd() {
    [ "$*" = "activity crash --user 0 com.android.providers.media.module" ] || exit 99
    touch requested
}
sh() {
    [ "$1" = /system/etc/download_probe.bin ] || exit 99
    case "$2" in
        publish) echo data > test.png ;;
        remove) touch removed ;;
        *) exit 99 ;;
    esac
}
sleep() { :; }
"""


class ProviderRestartTest(unittest.TestCase):
    def simulate(self, old="", new=""):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn(old, MOCK)
            code = MOCK.replace(old, new) + PROBE.replace("/storage/emulated/0/Download/MID4X10.png", "test.png")
            result = subprocess.run(["bash", "-c", code], cwd=tmp, capture_output=True, timeout=5,
                                    env={"PATH": "/usr/bin:/bin"})
            return result, (Path(tmp) / "requested").exists()

    def test_guest(self):
        result, requested = self.simulate()
        self.assertTrue(requested)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count(b"MID4X10-download-ok"), 2)
        for old, new in (("echo provider-restart", "echo other"), ("echo userdebug", "echo user"),
                         ("echo 2000", "echo 0"), ("echo Enforcing", "echo Permissive"),
                         ("echo 300", "echo 300 301"), ("echo data > test.png", "return 1")):
            result, requested = self.simulate(old, new)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(requested)
        for old, new in (("echo 400", "echo 300"), ("removed ]; then echo 400", "removed ]; then echo 410"),
                         ("echo data > test.png", "touch test.png")):
            result, requested = self.simulate(old, new)
            self.assertTrue(requested)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout.count(b"MID4X10-download-ok"), 1)

    def test_replacement_must_survive_readback(self):
        log = LOG.replace(REMOVE, EVENTS + REMOVE)
        died = b"103.000 42 43 I am_proc_died: [0,400,com.android.providers.media.module,0,1]\n"
        for marker in (REMOVE, b"deleted pixels=57600", b"MID4X10-download-deleted"):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                verify(log.replace(marker, died + marker))
        self.assertEqual(verify(log + died), 2222)
        other = died.replace(b"com.android.providers.media.module", b"com.android.settings")
        self.assertEqual(verify(log.replace(REMOVE, other + REMOVE)), 2222)

    def test_replay(self):
        log = LOG.replace(REMOVE, EVENTS + REMOVE)
        self.assertEqual(verify(log.replace(b"\n", b"\r\n")), 2222)
        for line in EVENTS.splitlines(keepends=True):
            for substitute in (b"", line * 2):
                with self.assertRaises(ValueError):
                    verify(log.replace(line, substitute))
        for bad in (EVENTS + LOG, LOG + EVENTS, log.replace(b"400", b"300"),
                    log.replace(b"400 408", b"300 408"), log.replace(b"102.345", b"101.220"),
                    log.replace(b"emulated;0", b"emulated;1"), log.replace(b"57600", b"57599"),
                    log.replace(b"101.000 42", b"101.000 43"), log + b"Kernel panic", log.replace(b"1882", b"1731")):
            with self.assertRaises(ValueError):
                verify(bad)
