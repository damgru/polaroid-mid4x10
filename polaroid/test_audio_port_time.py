"""Exercise the VM-only timing patch without Android or a connected device."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SOURCE = Path("services/audiopolicy/service/AudioPolicyInterfaceImpl.cpp")
PATCH = Path(__file__).resolve().parent / "android/mid4x10-audio-port-time.patch"


@unittest.skipUnless(os.getenv("AOSP"), "needs the original Android 17 service source")
class PortTimingTest(unittest.TestCase):
    def test_intervals_and_failed_counters(self):
        self.measure(False)

    def test_optional_runnable_delay(self):
        self.measure(True)

    def measure(self, wait):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = root / SOURCE
            source.parent.mkdir(parents=True)
            source.write_bytes((Path(os.environ["AOSP"]) / "frameworks/av" / SOURCE).read_bytes())
            subprocess.run(["git", "apply", PATCH], cwd=root, check=True)
            if wait:
                extra = PATCH.with_name("mid4x10-audio-port-wait.patch")
                subprocess.run(["git", "apply", extra], cwd=root, check=True)
            code = source.read_text()
            start = code.index("Status AudioPolicyService::listAudioPorts(")
            body = code[start:code.index("\n}", start)]
            # Keep the actual sampling, subtraction, format and error paths.
            # Replace Android operations with deterministic time steps.
            sample = body[body.index("    struct Sample"):body.index("    audio_port_role_t role")]
            report = body[body.index("    const Sample done"):]
            positions = [body.index(text) for text in (
                "entry = sample()", "waiting = sample()", "lock_guard _l(mMutex)",
                "locked = sample()", "mAudioPolicyManager->listAudioPorts(",
                "copied = sample()", "unlocked = sample()", "mustAnonymizeBluetoothAddress(",
                "checked = sample()", "if (redact)", "anonymizePortBluetoothAddress(",
                "masked = sample()", "convertRange(", "done = sample()", "ALOGI(")]
            self.assertEqual(positions, sorted(positions))
            harness = r"""
#include <cstdio>
#include <fcntl.h>
#include <unistd.h>
#include <initializer_list>
#include <sys/resource.h>
#include <time.h>
#define ALOGI(...) std::printf(__VA_ARGS__)
#define gettid() 73
struct Status { static int ok() { return 0; } };
int step, fail;
namespace android::base {
struct unique_fd {
    int fd;
    explicit unique_fd(int n): fd(n) {}
    int get() const { return fd; }
};
}
int openStats(const char*, int) { return fail == 4 ? -1 : 42; }
ssize_t readStats(int fd, char* out, size_t n, off_t off) {
    if (fd != 42 || off != 0 || (fail == 5 && step == 2)) return -1;
    if (fail == 6) return snprintf(out, n, "0 0 0\n");
    if (fail == 7) return snprintf(out, n, "1 100 2");
    return snprintf(out, n, "1 %d 2\n", fail == 8 && step == 6 ? 1 : step * step);
}
#define open openStats
#define pread readStats
int readClock(clockid_t id, timespec* out) {
    if ((fail == 1 && step == 1) || (fail == 3 && step == 5)) return -1;
    const int us = id == CLOCK_MONOTONIC ? 999990 + step * step * 100 : step * 10;
    *out = {us / 1000000, us % 1000000 * 1000L};
    return 0;
}
int readUsage(int who, rusage* out) {
    if (who != RUSAGE_THREAD || (fail == 2 && step == 3)) return -1;
    out->ru_majflt = step;
    out->ru_nvcsw = step * 2;
    out->ru_nivcsw = step * 3;
    return 0;
}
#define clock_gettime readClock
#define getrusage readUsage
int measure() {
    step = 0;
""" + sample + """
    ++step; waiting = sample();
    ++step; locked = sample();
    ++step; copied = sample();
    ++step; const Sample unlocked = sample();
    ++step; const Sample checked = sample();
    ++step; const Sample masked = sample();
    ++step;
""" + report + """
}
int main() {
    for (fail = 0; fail <= MAX_FAILURE; ++fail) if (measure() != 0) return 1;
}
"""
            subprocess.run(["c++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-x", "c++",
                            "-DMAX_FAILURE=" + ("8" if wait else "3"),
                            "-", "-o", "measure"], input=harness, text=True, cwd=root, check=True)
            total = ("MidPorts tid=73 start=999990 wall=100,300,500,4000 cpu=10,10,10,40 "
                     "major=7 switches=14,21")
            tail = ("MidPortsTail tid=73 start=999990 wall=700,900,1100,1300 cpu=10,10,10,10 "
                    "major=1,1,1,1")
            # Failed aggregate reads suppress both records. A failed tail
            # sample preserves the original aggregate and suppresses only the tail.
            delays = "MidPortsWait tid=73 start=999990 ns=1,3,5,7,9,11,13" if wait else ""
            fallback = (total + tail) * 5 if wait else ""
            self.assertEqual(subprocess.check_output(["./measure"], cwd=root, text=True),
                             total + tail + delays + total + fallback)


class PortTimeoutTest(unittest.TestCase):
    def test_only_the_matching_post_provider_sample(self):
        from check_audio_port_timeout import report

        prefix = "I/AudioPolicyInterfaceImpl(  42): MidPorts"
        total = prefix + " tid=55 start=21 wall=1,2,3,10 cpu=1,1,1,4 major=3 switches=0,2"
        tail = prefix + "Tail tid=55 start=21 wall=1,2,3,4 cpu=1,1,1,1 major=1,0,0,1"
        rows = [total, tail, "MID4X10-window-end",
                "12-20 04:01:02.345678 10047  321  321 I MidWebVideo: PROVIDER com.android.webview",
                total, tail, "F/TimeCheck( 42): TimeCheck timeout for IAudioPolicyService::listAudioPorts "
                "scheduled 04:01:03.123 on thread 55",
                "F/libc    ( 42): Fatal signal 6 (SIGABRT), code -1 (SI_QUEUE) in tid 55 (binder:42_2), "
                "pid 42 (audioserver)"]

        def read(lines):
            return report("\r\n".join(lines).encode())

        self.assertEqual(read(rows), dict(wall_us=16, cpu_us=7, major_faults=3, manager_wall_us=3,
                                          manager_cpu_us=1, conversion_wall_us=4, conversion_cpu_us=1,
                                          conversion_major_faults=1))
        wait = prefix + "Wait tid=55 start=21 ns=1,2,3,4,5,6,7"
        observed = read(rows[:6] + [wait] + rows[6:])
        self.assertEqual([observed[k] for k in ("wait_ns", "manager_wait_ns", "conversion_wait_ns")],
                         [28, 3, 7])
        for extra in ([wait, wait], [wait[:-2]], [wait.replace("start=21", "start=22")]):
            with self.assertRaises(ValueError):
                read(rows[:6] + extra + rows[6:])
        for old, new in (("tid=55", "tid=56"), ("(  42)", "(  43)"), ("start=21", "start=22"),
                         ("3,4", "3,5"), ("cpu=1", "cpu=2"), ("major=1", "major=3")):
            with self.subTest(field=old), self.assertRaises(ValueError):
                read(rows[:5] + [tail.replace(old, new)] + rows[6:])
        for bad in (rows[:-1], rows[:5] + rows[4:], rows[:4] + rows[6:], rows[3:],
                    rows[:-1] + [rows[-1].replace("tid 55", "tid 56")]):
            with self.assertRaises(ValueError):
                read(bad)
