"""Compare the Android playback session check before and after the patch."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


def check_body(source):
    start = source.index("        uid_t uid =", source.index("// all tracks in same audio session"))
    end = source.index("// Set DIRECT/OFFLOAD", start)
    return source[start:end]


@unittest.skipUnless(os.getenv("AOSP"), "needs the original Android 17 playback source")
class PlaybackSessionTest(unittest.TestCase):
    def test_strategy_decisions_and_query_count(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            path = Path("services/audioflinger/Threads.cpp")
            original = (Path(os.environ["AOSP"]) / "frameworks/av" / path).read_text()
            (root / path).parent.mkdir(parents=True)
            (root / path).write_text(original)
            patch = Path(__file__).resolve().parent / "android/mid4x10-audio-session.patch"
            subprocess.run(["git", "apply", patch], cwd=root, check=True)
            updated = (root / path).read_text()
            harness = r"""
#include <cassert>
#include <optional>
#include <sys/types.h>
#define ALOGE(...) ((void)0)
using product_strategy_t = unsigned;
struct Track {
    bool external;
    int session, stream;
    bool isExternalTrack() const { return external; }
    int sessionId() const { return session; }
    int streamType() const { return stream; }
};
Track* mPlaybackTracksView[4];
struct { int uid; } attributionSource{10135};
constexpr int sessionId = 1, BAD_VALUE = -22;
unsigned queries;
unsigned getStrategyForStream(int stream, uid_t uid) {
    assert(uid == 10135);
    ++queries;
    return stream == 0 ? 0u : (stream == 3 ? ~0u : 7u);
}
"""
            for name, source in (("before", original), ("after", updated)):
                harness += f"int {name}(int streamType) {{ int lStatus = 0;\n"
                harness += check_body(source)
                harness += "Exit: return lStatus; }\n"
            harness += r"""
int main() {
    Track tracks[4];
    // Each slot is empty or one of 2 external flags x 2 sessions x 4 streams.
    for (int n = 0; n < 17*17*17*17; ++n) {
        int value = n;
        for (int i = 0; i < 4; ++i, value /= 17) {
            int k = value % 17 - 1;
            tracks[i] = {bool(k & 8), (k >> 2) & 1, k & 3};
            mPlaybackTracksView[i] = k < 0 ? nullptr : &tracks[i];
        }
        for (int stream = 0; stream < 4; ++stream) {
            queries = 0;
            int expected = before(stream);
            unsigned previous = queries;
            queries = 0;
            assert(after(stream) == expected);
            unsigned count = queries;
            assert(count <= previous);
            unsigned matches = 0;
            for (auto t : mPlaybackTracksView) {
                if (!t || !t->external || t->session != sessionId) continue;
                ++matches;
                if (getStrategyForStream(stream, 10135) != getStrategyForStream(t->stream, 10135))
                    break;
            }
            assert(count == (matches ? 1 + matches : 0));
        }
    }
}
"""
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O2",
                            "-x", "c++", "-", "-o", "session"], cwd=root,
                           input=harness, text=True, check=True)
            subprocess.run(["./session"], cwd=root, check=True)
