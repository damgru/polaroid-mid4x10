"""Run only the Wi-Fi VM's BOOT_COMPLETED gate with a scripted logcat and clock."""
import os
from pathlib import Path
import subprocess
import unittest


SCRIPT = Path(__file__).parent / "ram/wifi_guest/after-boot.sh"
GOOD = "01-01 01:39:13.235  553  587 I UserController: Finished processing BOOT_COMPLETED for u0"
FOLLOW = "-k 3 875 logcat -b system -v threadtime -m 1 -e ^Finished processing BOOT_COMPLETED for u0$ -s UserController:I *:S"
DUMP = "-k 3 12 logcat -b system -d -v threadtime -s UserController:I *:S"
MOCK = r"""
exec 3>&1
note() { echo "$1"; }
sleep() { echo "sleep $1"; }
timeout() {
    echo "$*" >&3
    case " $* " in
        *' -d '*) printf '%s\n' "$snapshot" ;;
        *) printf '%s\n' "$stream" ;;
    esac
}
"""


def wait(stream, snapshot="", clock="975.00"):
    script = SCRIPT.read_text()
    gate = script[script.index("note service-start"):script.index("log -p i -t MidWifiGate")]
    # Feed the shell's real read builtin from stdin rather than the host uptime.
    result = subprocess.run(["sh", "-c", MOCK + gate.replace(" < /proc/uptime", "")],
                            env=dict(os.environ, stream=stream, snapshot=snapshot),
                            input=f"100.00\n{clock}\n", capture_output=True, text=True, timeout=5)
    return result.returncode, result.stdout.splitlines()


class BootWait(unittest.TestCase):
    def test_follow_exact_broadcast_without_sleep(self):
        self.assertEqual(wait(GOOD), (0, ["service-start", FOLLOW, "broadcast-observed"]))

    def test_recover_dropped_reader(self):
        self.assertEqual(wait("", GOOD), (0, ["service-start", FOLLOW, DUMP, "broadcast-observed"]))

    def test_reject_other_user_package_tag_or_priority(self):
        for line in (GOOD + ", package: example", GOOD.replace("u0", "u10"),
                     GOOD.replace("UserController", "ActivityManager"), GOOD.replace(" I ", " W ")):
            with self.subTest(line=line):
                self.assertEqual(wait(line, line), (20, ["service-start", FOLLOW, DUMP,
                                                         "broadcast-unconfirmed"]))

    def test_fallback_shares_deadline(self):
        self.assertEqual(wait("", clock="102.50\n970.00\n975.25"),
                         (20, ["service-start", FOLLOW, DUMP, "sleep 25", DUMP, "sleep 5",
                               DUMP, "broadcast-unconfirmed"]))
