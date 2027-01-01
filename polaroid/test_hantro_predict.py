"""Check the reference and replacement macroblock of the RK3126 P picture."""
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
    static uint8_t ref[HANTRO_CAPTURE], pic[HANTRO_CAPTURE], wrong[HANTRO_CAPTURE];
    assert(fread(ref, 1, VISIBLE, stdin) == VISIBLE);
    assert(fread(pic, 1, VISIBLE, stdin) == VISIBLE);
    assert(fread(wrong, 1, VISIBLE, stdin) == VISIBLE && getchar() == EOF);
    assert(decoded_idr(ref, sizeof(ref)));
    assert(!decoded_predicted(ref, sizeof(ref)));
    assert(!decoded_predicted(wrong, sizeof(wrong)));
    assert(!decoded_predicted(NULL, sizeof(pic)));
    assert(!decoded_predicted(pic, VISIBLE));
    assert(!decoded_idr(pic, sizeof(pic)));
    assert(decoded_predicted(pic, sizeof(pic)));

    // Stale reference pixels in the replacement tile or a wrong reference
    // in the skipped area must fail, even for one sample on either plane.
    const unsigned offsets[] = {0, WIDTH * HEIGHT, WIDTH * HEIGHT + 1,
                                WIDTH * HEIGHT - 1, VISIBLE - 2, VISIBLE - 1};
    for (unsigned i = 0; i < sizeof(offsets) / sizeof(offsets[0]); ++i) {
        unsigned pos = offsets[i];
        uint8_t expected = pic[pos];
        pic[pos] = i < 3 ? wrong[pos] : ref[pos];
        assert(!decoded_predicted(pic, sizeof(pic)));
        pic[pos] = expected;
    }
    memset(pic + VISIBLE, 0xff, sizeof(pic) - VISIBLE);
    assert(decoded_predicted(pic, sizeof(pic)));
}
"""


@unittest.skipUnless(shutil.which("ffmpeg"), "requires ffmpeg")
class HantroPredictTests(unittest.TestCase):
    def decode(self, index):
        stream = h264_frame.headers() + h264_frame.idr(index) + h264_frame.predicted()
        frames = subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-threads", "1", "-f", "h264", "-i", "-",
             "-threads", "1", "-pix_fmt", "nv12", "-f", "rawvideo", "-"],
            input=stream, stdout=subprocess.PIPE, check=True, timeout=30).stdout
        width, height = h264_frame.WIDTH, h264_frame.HEIGHT
        size = width * height * 3 // 2
        self.assertEqual(len(frames), 2 * size)
        reference, picture = frames[:size], frames[size:]
        expected = bytearray(reference)
        for row in range(height - 16, height):
            end = (row + 1) * width
            expected[end - 16:end] = bytes([222]) * 16
        for row in range(height // 2 - 8, height // 2):
            end = (height + row + 1) * width
            expected[end - 16:end] = bytes([44, 208]) * 8
        self.assertTrue(picture == expected, f"unexpected P picture for reference {index}")
        return reference, picture

    def test_reference_substitution(self):
        _, picture = self.decode(0)
        _, other = self.decode(1)
        self.assertEqual(sum(a == b for a, b in zip(picture, other)), 16 * 16 + 2 * 8 * 8)

    @unittest.skipUnless(shutil.which("cc"), "requires cc")
    def test_capture(self):
        ref, pic = self.decode(0)
        _, wrong = self.decode(1)
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "check"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-I", Path(__file__).parent / "ram", "-x", "c", "-", "-o", binary],
                           input=HOST, text=True, check=True)
            subprocess.run([binary], input=ref + pic + wrong, cwd=tmp, check=True, timeout=5)
