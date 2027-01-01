"""Decode both RK3126 IDRs as a single stream and reject stale capture bytes."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from ram import h264_frame


HOST = r"""
#include <assert.h>
#include <stdio.h>
#include <time.h>
#include "hantro_frame.h"

int main(void)
{
    static uint8_t first[HANTRO_CAPTURE], next[HANTRO_CAPTURE];
    assert(fread(first, 1, VISIBLE, stdin) == VISIBLE);
    assert(fread(next, 1, VISIBLE, stdin) == VISIBLE && getchar() == EOF);
    assert(decoded_idr(first, sizeof(first)));
    assert(decoded_frame(next, sizeof(next), 1));
    assert(!decoded_frame(next, sizeof(next), 0));
    assert(!decoded_frame(first, sizeof(first), 1));
    assert(!decoded_frame(first, sizeof(first), 2));
    assert(!decoded_frame(next, sizeof(next), 3));
    assert(!decoded_frame(next, VISIBLE, 1));
    for (unsigned i = 0; i < VISIBLE; ++i)
        assert(first[i] != next[i]);

    // Reusing the buffer must overwrite even the final Y, U and V samples.
    const unsigned offsets[] = { WIDTH * HEIGHT - 1, VISIBLE - 2, VISIBLE - 1 };
    for (unsigned i = 0; i < sizeof(offsets) / sizeof(offsets[0]); ++i) {
        unsigned pos = offsets[i];
        uint8_t expected = next[pos];
        next[pos] = first[pos];
        assert(!decoded_frame(next, sizeof(next), 1));
        next[pos] = expected;
    }
    memset(next + VISIBLE, 0xff, sizeof(next) - VISIBLE);
    assert(decoded_frame(next, sizeof(next), 1));
}
"""


class HantroPairTests(unittest.TestCase):
    def test_indices(self):
        self.assertEqual(h264_frame.idr(), h264_frame.idr(0))
        for index in (-1, 2):
            with self.assertRaises(ValueError):
                h264_frame.idr(index)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("cc"), "requires ffmpeg and cc")
    def test_consecutive_idrs(self):
        stream = h264_frame.headers() + h264_frame.idr(0) + h264_frame.idr(1)
        frames = subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-threads", "1", "-f", "h264", "-i", "-",
             "-threads", "1", "-pix_fmt", "nv12", "-f", "rawvideo", "-"],
            input=stream, stdout=subprocess.PIPE, check=True, timeout=30).stdout
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "check"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-I", Path(__file__).parent / "ram", "-x", "c", "-", "-o", binary],
                           input=HOST, text=True, check=True)
            subprocess.run([binary], input=frames, cwd=tmp, check=True, timeout=5)
