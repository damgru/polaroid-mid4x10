"""Exercise the VM Cleaner handoff with the real Android 17 WorkQueue."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PATCH = Path(__file__).resolve().parent / "android/mid4x10-render-retire.patch"


def method(path, signature):
    source = path.read_text()
    start = source.index(signature)
    return source[start:source.index("\n}", start) + 2]


@unittest.skipUnless(os.getenv("AOSP"), "requires Android 17 HWUI sources")
class RenderRetireTest(unittest.TestCase):
    def test_draw_fence_and_ownership(self):
        hwui = Path(os.environ["AOSP"]) / "frameworks/base/libs/hwui"
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            base = root / "libs/hwui"
            jni = base / "jni/android_graphics_HardwareRenderer.cpp"
            proxy = base / "renderthread/RenderProxy.cpp"
            for path in (jni, proxy, proxy.with_suffix(".h")):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((hwui / path.relative_to(base)).read_bytes())
            subprocess.run(["git", "apply", "--unidiff-zero", PATCH], cwd=root, check=True)
            self.assertIn("void retireFromCleaner();", proxy.with_suffix(".h").read_text())
            for header in ("log/log.h", "utils/Timers.h"):
                path = root / header
                path.parent.mkdir()
                path.touch()
            code = root / "test.cpp"
            code.write_text(HARNESS + method(proxy, "RenderProxy::~RenderProxy()")
                            + method(proxy, "void RenderProxy::destroyContext()")
                            + method(proxy, "void RenderProxy::retireFromCleaner()")
                            + method(jni, "static void android_view_ThreadedRenderer_deleteProxy(")
                            + TRIAL)
            subprocess.run(["c++", "-std=c++17", "-pthread", "-I", root, "-I", hwui,
                            code, "-o", root / "test"], check=True)
            subprocess.run([root / "test"], check=True, timeout=10)


HARNESS = r"""
#include <algorithm>
#include <atomic>
#include <cassert>
#include <thread>
#include <string>
using nsecs_t = long long;
constexpr int SYSTEM_TIME_MONOTONIC = 0;
nsecs_t systemTime(int) { return 1; }
#include "thread/WorkQueue.h"

using JNIEnv = void;
using jobject = void*;
using jlong = long long;
constexpr int ANDROID_LOG_INFO = 4;
std::thread::id render;
std::atomic<int> draws{0}, reports{0}, contexts{0}, proxies{0}, detached{0};
void __android_log_print(int, const char* tag, const char*, long long, long long) {
    assert(std::this_thread::get_id() == render);
    assert(std::string(tag) == "MidRenderRetire");
    ++reports;
}
struct Context {
    ~Context() {
        assert(std::this_thread::get_id() == render);
        assert(detached == contexts + 1);
        assert(draws == contexts + 1);
        ++contexts;
    }
};
struct RenderProxy {
    struct Task {
        void setContext(void*, void*, void*) { ++detached; }
        ~Task() { ++proxies; }
    } mDrawFrameTask;
    struct {
        android::uirenderer::WorkQueue* q;
        auto& queue() { return *q; }
    } mRenderThread;
    Context* mContext = new Context;
    ~RenderProxy();
    void destroyContext();
    void retireFromCleaner();
};
"""

TRIAL = r"""
int main() {
    std::promise<void> drawing, release;
    std::mutex lock;
    android::uirenderer::WorkQueue queue([] {}, lock);
    auto retire = [](RenderProxy* p) {
        android_view_ThreadedRenderer_deleteProxy(nullptr, nullptr, reinterpret_cast<jlong>(p));
    };
    retire(nullptr);
    queue.post([&] {
        drawing.set_value();
        release.get_future().wait();
        assert(!proxies && !contexts && !detached);
    });
    std::thread worker([&] {
        render = std::this_thread::get_id();
        queue.process();
        queue.process();
    });
    drawing.get_future().wait();
    for (int i = 0; i < 64; ++i) {
        auto* p = new RenderProxy;
        p->mRenderThread.q = &queue;
        queue.post([p, i] {
            assert(proxies == i && detached == i && contexts == i);
            assert(p->mContext);
            ++draws;
        });
        retire(p);
    }
    assert(!reports && !proxies && !contexts && !detached);
    release.set_value();
    worker.join();
    assert(reports == 64 && proxies == 64 && contexts == 64 && detached == 64);

    std::promise<void> posted;
    android::uirenderer::WorkQueue sync([&] { posted.set_value(); }, lock);
    std::thread other([&] {
        render = std::this_thread::get_id();
        posted.get_future().wait();
        sync.process();
    });
    auto* p = new RenderProxy;
    p->mRenderThread.q = &sync;
    ++draws;
    delete p;
    assert(contexts == 65 && proxies == 65 && detached == 65 && reports == 64);
    other.join();
}
"""
