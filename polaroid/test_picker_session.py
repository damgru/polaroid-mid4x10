"""Run the guest shell flow with recorded command boundaries and no device."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from ram.picker_session import PICKER_SESSION, picker_finished


class PickerSessionTest(unittest.TestCase):
    def run_flow(self, fault=""):
        self.assertLess(len(PICKER_SESSION), 1024)
        self.assertEqual(PICKER_SESSION.count(b"\n"), 1)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / "stub"
            stub.write_text("""#!/bin/sh
echo "${0##*/} $*" >>calls
case "${0##*/}" in
 timeout) shift; exec "$@" ;;
 sh)
    case "$1" in
      -ec) exec /bin/sh "$@" ;;
      /system/etc/*)
        [ "$2" != "$FAULT" ] || exit 1
        if [ "$2" = verify ]; then
            if [ ! -e first ]; then touch first; echo partial; exit 1; fi
            echo checked
        fi ;;
      *) exit 2 ;;
    esac ;;
 dumpsys)
    echo "  mCurrentFocus=Window{abc u${USER_ID} com.android.providers.media.module/com.android.providers.media.photopicker.PhotoPickerActivity}" ;;
 cmd) [ "$FAULT" != tap ] ;;
 sleep) exit 0 ;;
esac
""")
            stub.chmod(0o700)
            for name in ("timeout", "sh", "dumpsys", "cmd", "sleep"):
                (root / name).symlink_to(stub)
            env = dict(os.environ, PATH=tmp + ":/usr/bin:/bin", FAULT=fault,
                       USER_ID="10" if fault == "focus" else "0")
            output = subprocess.check_output(["/bin/sh"], input=PICKER_SESSION, cwd=tmp,
                                             env=env, timeout=10)
            return output.splitlines(), (root / "calls").read_text().splitlines()

    def test_terminal_marker_must_not_match_shell_echo(self):
        self.assertFalse(picker_finished(PICKER_SESSION))
        for marker in (b"MID-picker-end", b"MID-grant-error"):
            self.assertFalse(picker_finished(b"echo " + marker + b"\n"))
            self.assertFalse(picker_finished(marker))
            self.assertTrue(picker_finished(marker + b"\r\n"))

    def test_exclusive_guest(self):
        from ram.secure_guest import boot
        for options in ({}, {"early_home": True, "video": True},
                        {"early_home": True, "touch": True}, {"early_home": True, "stop": b"done"}):
            with self.assertRaisesRegex(ValueError, "exclusive early home"):
                boot(Path("unused"), None, None, None, "", picker=True, **options)

    def test_select_once_and_retry_only_verification(self):
        lines, calls = self.run_flow()
        self.assertEqual(lines[-3:], [b"MID-picker-tapped", b"checked", b"MID-picker-end"])
        self.assertNotIn(b"partial", lines)
        self.assertEqual(calls.count("cmd input tap 63 278"), 1)
        self.assertEqual(calls.count("sh /system/etc/picker_probe.bin verify"), 2)
        self.assertEqual(calls.count("sh /system/etc/download_probe.bin remove"), 1)

    def test_fail_closed(self):
        for fault in ("publish", "start", "focus", "tap", "verify", "remove"):
            with self.subTest(fault=fault):
                lines, calls = self.run_flow(fault)
                self.assertEqual(lines[-1], b"MID-grant-error")
                self.assertNotIn(b"MID-picker-end", lines)
                self.assertEqual(calls.count("cmd input tap 63 278"),
                                 int(fault in ("tap", "verify", "remove")))
                self.assertEqual(calls.count("sh /system/etc/download_probe.bin remove"),
                                 int(fault == "remove"))
                if fault == "verify":
                    self.assertEqual(calls.count("sh /system/etc/picker_probe.bin verify"), 12)
