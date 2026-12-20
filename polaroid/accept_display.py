"""Read-only checks for the panel, focused activity and Silead registration."""
import re

SIZE = "wm size | grep '^Physical size:'"
WINDOW = ("dumpsys -t 15 window displays | "
          "grep -E '^[[:space:]]*(mCurrentFocus=.*com.android.launcher3/|mAwake=)'")
INPUT = """grep -E '^(N: Name="silead_ts"$|H: Handlers=|B: ABS=|$)' /proc/bus/input/devices"""


def has_touch(inputs):
    # Linux input_seq_print_bitmap prints high words first and separates
    # them with spaces. ABS_MT_SLOT, POSITION_X and POSITION_Y are all
    # in the high word on ARM32. Never combine bits from different devices.
    required = sum(1 << (code - 32) for code in (0x2f, 0x35, 0x36))
    for block in inputs.replace("\r\n", "\n").split("\n\n"):
        if 'N: Name="silead_ts"' not in block.splitlines():
            continue
        if not re.search(r"^H: Handlers=.*\bevent\d+\b", block, re.M):
            continue
        match = re.search(r"^B: ABS=([0-9a-f]{1,8}) [0-9a-f]{1,8}$", block, re.M)
        if match and int(match[1], 16) & required == required:
            return True
    return False


def check(run) -> dict[str, bool]:
    size = run(SIZE) or ""
    lines = [line.strip() for line in (run(WINDOW) or "").splitlines()]
    launcher = (r"mCurrentFocus=Window\{[0-9a-f]+ u0 com\.android\.launcher3/"
                r"(?:com\.android\.launcher3)?\.uioverrides\.QuickstepLauncher\}")
    return {
        "display_physical_1024x600": size.strip() == "Physical size: 1024x600",
        "display_launcher3_foreground": any(re.fullmatch(launcher, line) for line in lines),
        "display_screen_on": "mAwake=true mScreenOnEarly=true mScreenOnFully=true" in lines,
        "display_touch_multitouch_registered": has_touch(run(INPUT) or ""),
    }
