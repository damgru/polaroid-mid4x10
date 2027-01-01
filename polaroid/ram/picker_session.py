"""One serial command for the disposable 1024x600 userdebug picker guest."""

import re


# Let the picker populate Recent before selecting the single fixture. Never
# repeat input. Poll only the read-only verifier, suppressing partial output
# until the reader has both checked the pixels and regained focus.
PICKER_SESSION = (
    b"timeout 540 sh -ec '"
    b"echo MID-grant-start; "
    b"sh /system/etc/download_probe.bin publish; "
    b"sh /system/etc/picker_probe.bin start; echo MID-picker-launch; "
    b"sleep 85; "
    b'dumpsys -t 45 window displays | grep -E "^  mCurrentFocus=Window[{][0-9a-f]+ u0 '
    b'com[.]android[.]providers[.]media[.]module/com[.]android[.]providers[.]media[.]'
    b'photopicker[.]PhotoPickerActivity[}]$"; '
    b"echo MID-picker-ready; cmd input tap 63 278; echo MID-picker-tapped; "
    b"for n in 1 2 3 4 5 6 7 8 9 10 11 12; do "
    b"sleep 5; if result=$(timeout 55 sh /system/etc/picker_probe.bin verify); then "
    b'echo "$result"; sh /system/etc/download_probe.bin remove; '
    b"echo MID-picker-end; exit 0; fi; done; exit 1' || echo MID-grant-error\n"
)


def picker_finished(log):
    """Stop observation only. The host must still validate the complete transcript."""
    return (b"FATAL EXCEPTION IN SYSTEM PROCESS" in log or b"Kernel panic" in log
            or bool(re.search(rb"^(?:MID-grant-error|MID-picker-end)\r?\n", log, re.M)))
