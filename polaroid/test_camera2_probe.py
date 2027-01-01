"""Run the guest camera suite shell on the host with fake Android commands."""
from pathlib import Path
import subprocess
import tempfile
import unittest


PROBE = Path(__file__).with_name("ram") / "camera2_probe.sh"
ANDROID = r"""
id() { echo 2000; }
getenforce() { echo Enforcing; }
getprop() {
    case "$1" in
        ro.build.version.sdk) echo 37 ;;
        sys.boot_completed) echo 1 ;;
        *) return 1 ;;
    esac
}
am() { echo 0; }
service() { echo 'Service media.camera: found'; }
cmd() {
    echo "$*" >> commands
    case "$1 $2" in
        'package list') return "$list_status" ;;
        'package install') cat > data/app/test/base.apk ;;
        'package path') echo package:data/app/test/base.apk ;;
        'package grant'|'activity force-stop') ;;
        'activity start')
            case "$*" in
                *' --ez query true --ez window true --ez repeat true') echo 445 > pid ;;
                *' --ez paired true') echo 444 > pid ;;
                *' --ez jpeg true') echo 442 > pid ;;
                *' --ez repeat true') echo 443 > pid ;;
                *'/.Probe'|*'/.Probe --ez query true') echo 441 > pid ;;
                *) return 2 ;;
            esac ;;
        *) return 2 ;;
    esac
}
pidof() {
    if [[ $ambiguous == yes ]]; then echo "441 442"; else cat pid; fi
}
timeout() {
    [[ $1 == 240 && $2 == logcat ]] || return 2
    shift 2
    while [[ $# -gt 1 && $1 != -e ]]; do shift; done
    [[ $1 == -e ]] || return 2
    local current=$(cat pid)
    local close="Disconnected client for camera 1 for PID $current"
    [[ $close =~ $2 && ! ${close}0 =~ $2 ]] || return 2
    echo "I/MidCamera2Probe( ${current}0): START stale"
    cat history
    if [[ $current == 442 && $gap == yes ]]; then echo "E/MidCameraHAL(  401): late failure"; fi
    echo "I/MidCamera2Probe(  $current): START current" | tee -a history
    if [[ $current == "$fail_pid" ]]; then return 124; fi
    echo "I/CameraService(  400): disconnect: $close" | tee -a history
}
"""


class CameraSuiteShellTest(unittest.TestCase):
    def run_suite(self, fail_pid="", ambiguous="no", list_status="0", mode="suite", gap="no"):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data/app/test").mkdir(parents=True)
            (root / "MidCamera2Probe.bin").write_bytes(b"test APK")
            (root / "history").touch()
            # Redirect only the two absolute Android paths into the temporary tree.
            script = PROBE.read_text().replace("/system/etc/", "").replace("/data/app/", "data/app/")
            result = subprocess.run(
                ["bash", "-c", ANDROID + script, "camera2_probe.sh", mode],
                cwd=root, env={"PATH": "/usr/bin:/bin", "fail_pid": fail_pid, "ambiguous": ambiguous,
                               "list_status": list_status, "gap": gap},
                capture_output=True, text=True, timeout=5)
            return result, (root / "commands").read_text().splitlines()

    def test_one_install_three_processes_without_replayed_history(self):
        result, calls = self.run_suite()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sum(call.startswith("package install ") for call in calls), 1)
        self.assertEqual([call.split()[1] for call in calls if call.startswith("activity ")],
                         ["start", "force-stop", "start", "force-stop", "start"])
        expected = []
        for pid, mode in enumerate(("burst", "jpeg", "repeat"), 441):
            expected.extend([
                f"MID4X10-camera2-mode={mode}",
                f"MID4X10-camera2-pid={pid}",
                f"I/MidCamera2Probe(  {pid}): START current",
                f"I/CameraService(  400): disconnect: Disconnected client for camera 1 for PID {pid}",
            ])
        self.assertEqual(result.stdout.splitlines(), expected + ["MID4X10-camera2-suite-end"])

    def test_failed_inventory_cannot_be_treated_as_an_empty_package_list(self):
        result, calls = self.run_suite(list_status="7")
        self.assertEqual(result.returncode, 7)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("package list "))

    def test_window_requests_repeating_preview(self):
        result, calls = self.run_suite(mode="window")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "MID4X10-camera2-pid=443")
        self.assertTrue(calls[-1].endswith("/.Probe --ez window true --ez repeat true"))

    def test_paired_launch_uses_a_single_intent(self):
        result, calls = self.run_suite(mode="paired")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "MID4X10-camera2-pid=444")
        self.assertTrue(calls[-1].endswith("/.Probe --ez paired true"))

    def test_query_is_requested_for_each_launch(self):
        result, calls = self.run_suite(mode="suite-query")
        self.assertEqual(result.returncode, 0, result.stderr)
        starts = [call.split("/.Probe")[1] for call in calls if call.startswith("activity start")]
        self.assertEqual(starts, [" --ez query true", " --ez query true --ez jpeg true",
                                  " --ez query true --ez repeat true"])

    def test_all_modes_in_one_install(self):
        result, calls = self.run_suite(mode="suite-all")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sum(call.startswith("package install ") for call in calls), 1)
        self.assertEqual([call.split()[1] for call in calls if call.startswith("activity ")],
                         ["start"] + ["force-stop", "start"] * 4)
        starts = [call.split("/.Probe")[1] for call in calls if call.startswith("activity start")]
        self.assertEqual(starts, [" --ez query true" + flags for flags in
                                  ("", " --ez jpeg true", " --ez repeat true", " --ez paired true",
                                   " --ez window true --ez repeat true")])
        expected = []
        for pid, mode in enumerate(("burst", "jpeg", "repeat", "paired", "window"), 441):
            expected.extend([
                f"MID4X10-camera2-mode={mode}",
                f"MID4X10-camera2-pid={pid}",
                f"I/MidCamera2Probe(  {pid}): START current",
                f"I/CameraService(  400): disconnect: Disconnected client for camera 1 for PID {pid}",
            ])
        self.assertEqual(result.stdout.splitlines(), expected + ["MID4X10-camera2-suite-end"])

    def test_preserve_errors_between_clients(self):
        result, _ = self.run_suite(gap="yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("late failure"), 1)
        self.assertIn("late failure\nI/MidCamera2Probe(  442): START", result.stdout)

    def test_all_requires_final_disconnect(self):
        result, _ = self.run_suite(mode="suite-all", fail_pid="445")
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertIn("MID4X10-camera2-pid=445", result.stdout)
        self.assertNotIn("MID4X10-camera2-suite-end", result.stdout)

    def test_multiple_processes_abort_before_reading_logcat(self):
        result, calls = self.run_suite(ambiguous="yes")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["MID4X10-camera2-mode=burst"])
        self.assertEqual(sum(call.startswith("activity start ") for call in calls), 1)

    def test_jpeg_logcat_timeout_propagates_through_sed_and_stops_suite(self):
        result, calls = self.run_suite(fail_pid="442")
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertIn("MID4X10-camera2-pid=442", result.stdout)
        self.assertNotIn("MID4X10-camera2-mode=repeat", result.stdout)
        self.assertNotIn("MID4X10-camera2-suite-end", result.stdout)
        self.assertFalse(any("--ez repeat" in call for call in calls))


if __name__ == "__main__":
    unittest.main()
