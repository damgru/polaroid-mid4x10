"""Exercise the actual Android strategy query with a checked host mutex."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SOURCE = Path("services/audiopolicy/service/AudioPolicyInterfaceImpl.cpp")
PATCHES = Path(__file__).resolve().parent / "android"


@unittest.skipUnless(os.getenv("AOSP"), "needs the original Android 17 service source")
class StrategyTest(unittest.TestCase):
    def test_strategy_snapshot(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = root / SOURCE
            source.parent.mkdir(parents=True)
            source.write_bytes((Path(os.environ["AOSP"]) / "frameworks/av" / SOURCE).read_bytes())
            for patch in ("port-time", "port-wait", "strategy"):
                subprocess.run(["git", "apply", PATCHES / f"mid4x10-audio-{patch}.patch"],
                               cwd=root, check=True)
            code = source.read_text()
            start = code.index("Status AudioPolicyService::listAudioProductStrategies(")
            method = code[start:code.index("\n}", start) + 2]
            harness = r"""
#include <cassert>
#include <cstdio>
#include <mutex>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>
#include <vector>

struct Status {
    int code;
    static Status ok() { return {0}; }
};
constexpr int NO_INIT = -1;
Status binderStatusFromStatusT(int code) { return {code}; }
#define RETURN_IF_BINDER_ERROR(expr) do { Status s = (expr); if (s.code) return s; } while (0)
#define VALUE_OR_RETURN_BINDER_STATUS(expr) ({ auto r = (expr); if (r.error) return Status{r.error}; r.value; })

// Set independent times at lock acquisition, release and AIDL conversion.
int step;
int failedStep = -1;
int readClock(clockid_t id, timespec* out) {
    if (step == failedStep) return -1;
    const int us = id == CLOCK_MONOTONIC ? 999990 + step * step * 100 : step * 10;
    *out = {us / 1000000, us % 1000000 * 1000L};
    return 0;
}
int readUsage(int who, rusage* out) {
    assert(who == RUSAGE_THREAD);
    out->ru_majflt = step;
    return 0;
}
#define clock_gettime readClock
#define getrusage readUsage

struct Mutex {
    bool held = false;
    void lock() { assert(!held); held = true; step = 1; }
    void unlock() { assert(held); held = false; step = 2; }
};
namespace audio_utils { using lock_guard = std::lock_guard<Mutex>; }
namespace media { using AudioProductStrategy = int; }
using AudioProductStrategyVector = std::vector<int>;

struct Manager {
    Mutex& mutex;
    int error = 0;
    int calls = 0;
    int listAudioProductStrategies(AudioProductStrategyVector& out) {
        assert(mutex.held);
        ++calls;
        out = {9, 2, 4};
        return error;
    }
};
struct AudioPolicyService {
    Mutex mMutex;
    Manager* mAudioPolicyManager = nullptr;
    int conversions = 0;
    int conversionError = 0;
    Status listAudioProductStrategies(std::vector<media::AudioProductStrategy>*);
    struct Result { int error; AudioProductStrategyVector value; };
    template<typename Output>
    Result convertContainer(const AudioProductStrategyVector& input, int (*convert)(int)) {
        assert(!mMutex.held);
        ++conversions;
        step = 3;
        Output out;
        for (auto v : input) out.push_back(convert(v));
        return {conversionError, out};
    }
};
int legacy2aidl_AudioProductStrategy(int value) { return 100 + value; }
#define ALOGI(...) do { assert(!mMutex.held); std::printf(__VA_ARGS__); } while (0)
#define gettid() 73
""" + method + r"""
int main() {
    AudioPolicyService service;
    Manager manager{service.mMutex};
    std::vector<int> result{42};
    auto query = [&](int expected, int calls, int conversions) {
        step = 0;
        assert(service.listAudioProductStrategies(&result).code == expected);
        assert(!service.mMutex.held);
        assert(manager.calls == calls && service.conversions == conversions);
        if (expected) assert(result == std::vector<int>{42});
    };
    query(NO_INIT, 0, 0);
    service.mAudioPolicyManager = &manager;
    manager.error = -2;
    query(-2, 1, 0);
    manager.error = 0;
    service.conversionError = -3;
    query(-3, 2, 1);
    service.conversionError = 0;
    query(0, 3, 2);
    assert((result == std::vector<int>{109, 102, 104}));
    // Failed measurements suppress the log without affecting the reply.
    for (failedStep = 0; failedStep <= 3; ++failedStep) {
        result.clear();
        query(0, 4 + failedStep, 3 + failedStep);
        assert((result == std::vector<int>{109, 102, 104}));
    }
}
"""
            subprocess.run(["c++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-x", "c++",
                            "-", "-o", "strategy"], input=harness, text=True, cwd=root, check=True)
            log = subprocess.check_output(["./strategy"], cwd=root, text=True)
            self.assertEqual(log, "MidStrategies tid=73 start=999990 wall=100,300,500 cpu=10,10,10 major=3")
