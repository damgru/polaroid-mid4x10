"""Run the patched RenderProxy teardown against the Android 17 WorkQueue."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PATCH = Path(__file__).resolve().parent / "android/mid4x10-render-delete-time.patch"


@unittest.skipUnless(os.getenv("AOSP"), "requires Android 17 HWUI sources")
class RenderDeleteTest(unittest.TestCase):
    def test_fence_and_clock_errors(self):
        hwui = Path(os.environ["AOSP"]) / "frameworks/base/libs/hwui"
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = root / "libs/hwui/renderthread/RenderProxy.cpp"
            source.parent.mkdir(parents=True)
            source.write_bytes((hwui / "renderthread/RenderProxy.cpp").read_bytes())
            subprocess.run(["git", "apply", "--unidiff-zero", PATCH], cwd=root, check=True)
            text = source.read_text()
            start = text.index("void RenderProxy::destroyContext() {")
            body = text[start:text.index("\n}", start) + 2]
            for header in ("log/log.h", "utils/Timers.h"):
                path = root / header
                path.parent.mkdir()
                path.touch()
            code = root / "test.cpp"
            code.write_text(HARNESS + body + TRIAL)
            subprocess.run(["c++", "-std=c++17", "-pthread", "-I", root, "-I", hwui,
                            code, "-o", root / "test"], check=True)
            subprocess.run([root / "test"], check=True, timeout=10)


HARNESS = r"""
#include <algorithm>
#include <atomic>
#include <cassert>
#include <cstdio>
#include <thread>
#include <string>
using nsecs_t = long long;
constexpr int SYSTEM_TIME_MONOTONIC = 0;
nsecs_t systemTime(int) { return 1; }
#include "thread/WorkQueue.h"

std::thread::id render;
std::atomic<int> calls, deleted, detached;
int failure;
std::string report;
int readClock(clockid_t id, timespec* out) {
    const int i = calls++;
    const int us[] = {100, 110, 2110, 5, 85, 2510, 2610};
    assert(i < 7);
    assert((std::this_thread::get_id() == render) == (i >= 2 && i <= 5));
    assert(id == ((i == 3 || i == 4) ? CLOCK_THREAD_CPUTIME_ID : CLOCK_MONOTONIC));
    if (failure == i) return -1;
    *out = {0, us[i] * 1000};
    return 0;
}
#define clock_gettime readClock
#define ANDROID_LOG_INFO 4
template<typename... Args>
void __android_log_print(int level, const char* tag, const char* fmt, Args... args) {
    assert(level == 4 && std::string(tag) == "MidRenderDelete" && report.empty());
    char msg[256];
    snprintf(msg, sizeof(msg), fmt, args...);
    report = msg;
}
struct Context {
    ~Context() {
        assert(std::this_thread::get_id() == render && detached == 1);
        ++deleted;
    }
};
struct RenderProxy {
    struct {
        void setContext(void*, void*, void*) { ++detached; }
    } mDrawFrameTask;
    struct {
        android::uirenderer::WorkQueue* q;
        auto& queue() { return *q; }
    } mRenderThread;
    Context* mContext = new Context;
    void destroyContext();
};
"""

TRIAL = r"""
int main() {
    for (failure = -1; failure < 7; ++failure) {
        calls = deleted = detached = 0;
        report.clear();
        std::promise<void> drawing, queued, release;
        std::mutex lock;
        std::atomic<int> wakes{0};
        android::uirenderer::WorkQueue queue([&] {
            if (++wakes == 2) queued.set_value();
        }, lock);
        RenderProxy proxy;
        proxy.mRenderThread.q = &queue;
        queue.post([&] {
            drawing.set_value();
            release.get_future().wait();
            assert(deleted == 0);
        });
        std::thread worker([&] {
            render = std::this_thread::get_id();
            queue.process();
            queue.process();
        });
        drawing.get_future().wait();
        auto caller = std::async(std::launch::async, [&] { proxy.destroyContext(); });
        queued.get_future().wait();
        assert(caller.wait_for(std::chrono::seconds(0)) == std::future_status::timeout);
        assert(deleted == 0 && detached == 1);
        release.set_value();
        caller.get();
        worker.join();
        assert(!proxy.mContext);
        proxy.destroyContext();
        assert(deleted == 1 && detached == 1 && calls == 7);
        if (failure == -1) {
            assert(report == "start=100 detach=10 queue=2000 destroy=400 return=100 cpu=80");
        } else {
            assert(report.empty());
        }
    }
}
"""
