"""Check the exact client PCM counters independently of the mixer's alignment."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from android.build_webview_probe import video_fixture


@unittest.skipUnless(shutil.which("c++"), "requires a C++ compiler")
class MixerInputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.binary = Path(tmp.name) / "input"
        harness = r"""
#include "MidInput.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <vector>

int main(int argc, char** argv) {
    MidInput in;
    if (argc > 1) {
        assert(argc == 2);
        const size_t width = std::strcmp(argv[1], "f32le") == 0 ? 4 : 2;
        assert(width == 4 || std::strcmp(argv[1], "s16le") == 0);
        uint8_t pcm[4462 * 4];
        size_t n;
        while ((n = fread(pcm, width, 4462, stdin)) != 0)
            in.accept(9, 48000, 1, width, pcm, n);
        assert(!ferror(stdin) && in.frames == 192000 && !in.blocks);
        assert(in.first < 4800 && in.last >= 192000 - 4800 && in.longest < 4800);
        return 0;
    }
    // A nonzero right channel immediately before and after a gap that
    // straddles both a client buffer boundary and a whole 100 ms block.
    std::vector<float> data(2 * (MidInput::limit + 1), -0.0f);
    data[2 * 4798 + 1] = -0.125f;
    data[2 * 9603 + 1] = 0.125f;
    data[2 * MidInput::limit] = 1.0f;
    in.accept(9, 48000, 2, 4, data.data(), 6100);
    in.accept(9, 48000, 2, 4, data.data() + 12200, MidInput::limit + 1 - 6100);
    assert(in.port == 9 && in.frames == MidInput::limit);
    assert(in.first == 4798 && in.last == 9603 && in.longest == 4804);
    assert(in.blocks == ((uint64_t{1} << 60) - 1 - 5));
    in = MidInput{};
    std::vector<int16_t> pcm(MidInput::limit);
    pcm[4800] = -32768;
    pcm[4801] = 1;
    in.accept(4, 48000, 1, 2, pcm.data(), pcm.size());
    assert(in.first == 4800 && in.last == 4801 && in.longest == 0);
    assert(in.blocks == ((uint64_t{1} << 60) - 1 - 2));
    for (int fault = 0; fault < 5; ++fault) {
        in = MidInput{};
        in.accept(9, 48000, 1, 2, pcm.data(), 100);
        in.accept(fault == 0 ? 8 : 9, fault == 1 ? 44100 : 48000,
                  fault == 2 ? 2 : 1, fault == 3 ? 4 : 2,
                  fault == 4 ? nullptr : pcm.data(), 100);
        in.accept(9, 48000, 1, 2, pcm.data(), 100);
        assert(in.port == -1 && in.frames == 100);
    }
}
"""
        subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O2",
                        "-I", Path(__file__).parent / "android", "-x", "c++", "-", "-o", cls.binary],
                       check=True, input=harness, text=True)

    def test_silence_boundaries(self):
        subprocess.run([self.binary], check=True)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_local_opus(self):
        encoders = subprocess.check_output(["ffmpeg", "-v", "error", "-encoders"])
        if b"libvpx-vp9" not in encoders or b"libopus" not in encoders:
            self.skipTest("requires VP9 and Opus")
        fixture = video_fixture(srgb=True, opus=True)["fixture.webm"]
        for fmt in ("s16le", "f32le"):
            with self.subTest(fmt=fmt):
                pcm = subprocess.check_output([
                    "ffmpeg", "-v", "error", "-xerror", "-fflags", "+noparse+nofillin",
                    "-i", "pipe:0", "-map", "0:a:0", "-f", fmt, "pipe:1",
                ], input=fixture)
                subprocess.run([self.binary, fmt], check=True, input=pcm)
