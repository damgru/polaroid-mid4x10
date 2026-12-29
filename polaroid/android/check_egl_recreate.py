"""Compile the Android 17 window recreation path with a controllable host EGL substitute."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

PIPE = Path("libs/hwui/pipeline/skia/SkiaOpenGLPipeline.cpp")
HARNESS = r"""
#include <cassert>
#include <cstdlib>
#include <memory>
#include <initializer_list>
#define LOG_ALWAYS_FATAL(...) std::abort()
enum class MakeCurrentResult { AlreadyCurrent, Failed, Succeeded };
struct Pipeline {
    bool mHardwareBuffer = false, surface = false, succeeds = false;
    bool already = false;
    int attempts = 0, binds = 0, mSwapBehavior = 0;
    std::shared_ptr<int> mNativeWindow = std::make_shared<int>();
    struct Thread {
        int contexts = 0;
        void requireGlContext() { contexts++; }
    } mRenderThread;
    bool isSurfaceReady() { return surface; }
    bool setSurface(int* window, int behavior) {
        assert(window && behavior == 0);
        attempts++;
        return surface = succeeds;
    }
    MakeCurrentResult makeCurrent() {
        RECREATE
        binds++;
        return already ? MakeCurrentResult::AlreadyCurrent : MakeCurrentResult::Succeeded;
    }
};
struct Context {
    Pipeline* mRenderPipeline;
    bool mStopped = false, mHaveNewSurface = false;
    int lost = 0;
    void setSurface(std::nullptr_t) {
        lost++;
        mRenderPipeline->mNativeWindow.reset();
    }
    bool makeCurrent() {
        CURRENT
    }
};
int main() {
    for (bool already : {false, true}) {
        Pipeline p;
        Context c{&p};
        p.already = already;
        bool canDraw = c.makeCurrent();
        assert(p.attempts == 1 && !p.surface);
        if (PATCHED) {
            assert(!canDraw && !p.mNativeWindow && !p.binds && c.lost == 1 && c.mHaveNewSurface);
            p.mNativeWindow = std::make_shared<int>();
        } else {
            assert(canDraw && p.binds == 1 && !c.lost);
        }
        p.succeeds = true;
        assert(c.makeCurrent() && p.surface && p.attempts == 2);
        assert(c.makeCurrent() && p.attempts == 2);
        c.mStopped = true;
        int previous = p.binds;
        assert(!c.makeCurrent() && p.binds == previous);
    }
    Pipeline offscreen;
    offscreen.mHardwareBuffer = true;
    Context c{&offscreen};
    assert(c.makeCurrent() && !offscreen.attempts && offscreen.mRenderThread.contexts == 1);
    offscreen.mHardwareBuffer = false;
    offscreen.mNativeWindow.reset();
    assert(c.makeCurrent() && !offscreen.attempts && offscreen.binds == 2);
}
"""


def check(aosp):
    base = aosp / "frameworks/base"
    canvas = (base / "libs/hwui/renderthread/CanvasContext.cpp").read_text()
    start = canvas.index("bool CanvasContext::makeCurrent() {") + len("bool CanvasContext::makeCurrent() {")
    body = canvas[start:canvas.index("\n}", start)]
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        path = work / PIPE
        path.parent.mkdir(parents=True)
        shutil.copyfile(base / PIPE, path)
        for patched in (False, True):
            if patched:
                patch = Path(__file__).resolve().with_name("mid4x10-egl-recreate.patch")
                subprocess.run(["git", "apply", patch], cwd=work, check=True)
            source = path.read_text()
            start = source.index("    if (mHardwareBuffer)", source.index("SkiaOpenGLPipeline::makeCurrent()"))
            branch = source[start:source.index("    EGLint error", start)]
            code = HARNESS.replace("RECREATE", branch).replace("CURRENT", body)
            (work / "test.cpp").write_text(code.replace("PATCHED", str(patched).lower()))
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "test.cpp", "-o", "test"], cwd=work, check=True)
            subprocess.run([work / "test"], cwd=work, check=True)
            print("PASS", "lost surface and reattach" if patched else "unpatched missing surface reproduced")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aosp", type=Path)
    check(parser.parse_args().aosp.resolve())
