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
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = root / SOURCE
            source.parent.mkdir(parents=True)
            source.write_bytes((Path(os.environ["AOSP"]) / "frameworks/av" / SOURCE).read_bytes())
            subprocess.run(["git", "apply", PATCH], cwd=root, check=True)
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
#include <initializer_list>
#include <sys/resource.h>
#include <time.h>
#define ALOGI(...) std::printf(__VA_ARGS__)
#define gettid() 73
struct Status { static int ok() { return 0; } };
int step, fail;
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
    for (fail = 0; fail <= 3; ++fail) if (measure() != 0) return 1;
}
"""
            subprocess.run(["c++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-x", "c++",
                            "-", "-o", "measure"], input=harness, text=True, cwd=root, check=True)
            total = ("MidPorts tid=73 start=999990 wall=100,300,500,4000 cpu=10,10,10,40 "
                     "major=7 switches=14,21")
            tail = ("MidPortsTail tid=73 start=999990 wall=700,900,1100,1300 cpu=10,10,10,10 "
                    "major=1,1,1,1")
            # Failed aggregate reads suppress both records. A failed tail
            # sample preserves the original aggregate and suppresses only the tail.
            self.assertEqual(subprocess.check_output(["./measure"], cwd=root, text=True),
                             total + tail + total)
