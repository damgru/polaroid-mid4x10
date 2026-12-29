"""Check the VM single-buffer variant with the actual MonoPipe call site."""

from pathlib import Path
import subprocess
import tempfile
import unittest


HOST = r"""
#include <algorithm>
#include <atomic>
#include <cassert>
#include <cstdint>
#include <sys/types.h>
#include <vector>
#include "helper.cc"

namespace android {
int64_t elapsedUs = 0;
int64_t uptimeNanos() { return elapsedUs * 1000; }
}
using useconds_t = unsigned;
static void waitUs(useconds_t us) { android::elapsedUs += us; }
#define usleep waitUs

struct Stream {
    char samples[4096 * 4] = {};
    std::vector<Stream*> mSinks{this};
    std::atomic<bool> mIoThreadIsRunning{true};
    size_t mBufferSizeFrames = 4096, mFrameSizeBytes = 4;
    int mSampleRate = 44100;
    int64_t drainUs = 93000;
    bool async = false;
    Stream& getContext() { return *this; }
    bool getAsyncCallback() { return async; }

    // Only the first quarter fits until the virtual reader drains the pipe.
    ssize_t write(const void* ptr, size_t count) {
        if (ptr == samples && count == 4096) return 1024;
        assert(ptr == samples + 4096 && count == 3072);
        return android::elapsedUs >= drainUs ? 3072 : 0;
    }
    void check(ssize_t expected, int64_t elapsedUs) {
        android::elapsedUs = 0;
        const size_t i = 0, frameCount = 4096;
        void* buffer = samples;
        #include "write.inc"
        assert(framesWritten == expected && android::elapsedUs == elapsedUs);
    }
};

int main() {
    Stream stream;
    stream.check(1024, 92879); // One buffer at 44.1 kHz expires just before drain.
    stream.mSampleRate = 8000;
    stream.check(4096, 93000);
    stream.drainUs = 101000;
    stream.check(1024, 100000);
    stream.mSampleRate = 0;
    stream.check(1024, 0);
    stream.mSampleRate = 44100;
    stream.async = true;
    stream.check(1024, 0);
    stream.async = false;
    stream.mSinks.push_back(&stream);
    stream.check(1024, 0);
}
"""


class OutputTest(unittest.TestCase):
    def test_output_budget_and_layout(self):
        patches = Path(__file__).resolve().parent / "android"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / "audio/aidl/default"
            source = base / "alsa/StreamAlsaMonoPipe.cpp"
            header = base / "include/core-impl/StreamAlsaMonoPipe.h"
            for path in (source, header):
                path.parent.mkdir(parents=True)
            # Just the two lines replaced by the original zero-context patch.
            lines = ["//"] * 210
            lines[130] = "            ssize_t framesWritten = mSinks[i]->write(buffer, frameCount);"
            lines[135] = '                             << framesLost << " frames";'
            source.write_text("\n".join(lines) + "\n")
            original = "//\n" * 60
            header.write_text(original)
            for name in ("sink", "output"):
                subprocess.run(["git", "apply", "--unidiff-zero",
                                patches / f"mid4x10-audio-{name}.patch"], cwd=root, check=True)
            self.assertEqual(header.read_text(), original)
            body = source.read_text()
            self.assertNotIn("mPcmWriteFailed", body)
            self.assertIn(lines[135], body)
            start = body.index("template <class Sink,")
            (root / "helper.cc").write_text(body[start:body.index("}  // namespace", start)])
            start = body.index("int64_t budgetNs = 0")
            (root / "write.inc").write_text(body[start:body.index("\n//", start)])
            (root / "test.cpp").write_text(HOST)
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "test.cpp", "-o", "test"], cwd=root, check=True, timeout=30)
            subprocess.run([root / "test"], cwd=root, check=True, timeout=5)
