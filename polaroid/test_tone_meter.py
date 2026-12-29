"""Feed the VM output meter synthetic stereo samples and the actual Opus fixture."""
import math
from pathlib import Path
import random
import shutil
import struct
import subprocess
import tempfile
import unittest

from android.build_webview_probe import video_fixture


@unittest.skipUnless(shutil.which("c++"), "requires a C++ compiler")
class ToneMeterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.binary = Path(tmp.name) / "meter"
        harness = r"""
#include "MidToneMeter.h"
#include <cstdio>

int main() {
    MidToneMeter meter;
    using Tone = MidToneMeter::Tone;
    unsigned char frame[4];
    unsigned count = 0;
    while (std::fread(frame, 1, 4, stdin) == 4) {
        const auto tone = meter.push(static_cast<int16_t>(frame[0] | frame[1] << 8),
                                     static_cast<int16_t>(frame[2] | frame[3] << 8));
        if (++count % 4410) {
            if (tone != Tone::Pending) return 1;
            continue;
        }
        switch (tone) {
        case Tone::Pending: return 2;
        case Tone::Silence: std::putchar('S'); break;
        case Tone::Other: std::putchar('X'); break;
        case Tone::Low: std::putchar('L'); break;
        case Tone::High: std::putchar('H'); break;
        }
    }
    return std::ferror(stdin) ? 3 : 0;
}
"""
        subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O2",
                        "-I", Path(__file__).parent / "android", "-x", "c++", "-", "-o", cls.binary],
                       check=True, input=harness, text=True)

    def test_classification(self):
        def wave(hz, amplitude):
            return [round(amplitude * math.sin(math.tau * hz * i / 44100 + 0.44)) for i in range(4410)]

        def block(left, right=None):
            return b"".join(struct.pack("<hh", a, b) for a, b in zip(left, left if right is None else right))

        low = wave(440, 8192)
        high = wave(880, 8192)
        zero = [0] * 4410
        rng = random.Random(17)
        cases = [
            (block(zero), b"S"),
            (block(wave(440, 16)), b"L"),
            (block(wave(880, 16)), b"H"),
            (block(wave(440, 32767)), b"L"),
            (block(wave(880, 32767)), b"H"),
            (block([-32768] * 4410), b"X"),
            (block([rng.randrange(-32768, 32768) for _ in low]), b"X"),
            (block(wave(450, 8192)), b"X"),
            (block(wave(660, 8192)), b"X"),
            (block(low, high), b"X"),
            (block(low, zero), b"X"),
            (block(low, [-x for x in low]), b"X"),
            (block([a + b // 4 for a, b in zip(low, high)]), b"X"),
            (block(low[:2205] + high[2205:]), b"X"),
            (block(high), b"H"),
            (block(low)[:-4], b""),
        ]
        result = subprocess.check_output([self.binary], input=b"".join(data for data, _ in cases))
        self.assertEqual(result, b"".join(expected for _, expected in cases))

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_webview_fixture(self):
        encoders = subprocess.check_output(["ffmpeg", "-v", "error", "-encoders"])
        if b"libvpx-vp9" not in encoders or b"libopus" not in encoders:
            self.skipTest("requires VP9 and Opus encoders")
        movie = video_fixture(srgb=True, opus=True)["fixture.webm"]
        pcm = subprocess.check_output([
            "ffmpeg", "-v", "error", "-xerror", "-threads", "1", "-fflags", "+noparse+nofillin",
            "-i", "pipe:0", "-map", "0:a:0", "-ar", "44100", "-ac", "2", "-f", "s16le", "pipe:1"
        ], input=movie)
        self.assertEqual(len(pcm), 44100 * 4 * 4)
        self.assertEqual(subprocess.check_output([self.binary], input=pcm), b"L" * 20 + b"H" * 20)
        # A half-block of leading silence puts the pitch change inside a window.
        offset = bytes(2205 * 4) + pcm + bytes(2205 * 4)
        self.assertEqual(subprocess.check_output([self.binary], input=offset), b"X" + b"L" * 19 + b"X" + b"H" * 19 + b"X")
