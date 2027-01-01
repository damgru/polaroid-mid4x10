"""Check 32 H.264 pictures across frame_num wrap in two alternating slots."""
import hashlib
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
    static uint8_t slot[2][HANTRO_CAPTURE];
    for (unsigned index = 0; index < 32; ++index) {
        uint8_t *current = slot[index % 2];
        if (index >= 2)
            assert(!decoded_chain(current, HANTRO_CAPTURE, index));
        assert(fread(current, 1, VISIBLE, stdin) == VISIBLE);
        assert(decoded_chain(current, HANTRO_CAPTURE, index));
        assert(!decoded_chain(current, VISIBLE, index));
        assert(!decoded_chain(current, HANTRO_CAPTURE, index ^ 16));
        if (!index) {
            assert(decoded_idr(current, HANTRO_CAPTURE));
            continue;
        }
        const uint8_t *ref = slot[(index - 1) % 2];
        assert(!decoded_chain(ref, HANTRO_CAPTURE, index));
        unsigned changes = 0;
        for (unsigned i = 0; i < VISIBLE; ++i)
            changes += ref[i] != current[i];
        assert(changes == 16 * 16 + 2 * 8 * 8);

        // Replace one Y, U or V sample of this picture's new tile with
        // its predecessor. The remainder of the reference must survive.
        unsigned x = WIDTH - index * 16;
        unsigned y = (HEIGHT - 16) * WIDTH + x;
        unsigned uv = WIDTH * HEIGHT + (HEIGHT / 2 - 8) * WIDTH + x;
        const unsigned pos[] = {y, uv, uv + 1};
        for (unsigned i = 0; i < 3; ++i) {
            uint8_t expected = current[pos[i]];
            current[pos[i]] = ref[pos[i]];
            assert(!decoded_chain(current, HANTRO_CAPTURE, index));
            current[pos[i]] = expected;
        }
    }
    assert(getchar() == EOF);
    assert(!decoded_chain(slot[1], HANTRO_CAPTURE, 32));
    assert(!decoded_chain(slot[1], HANTRO_CAPTURE, UINT32_MAX));
}
"""


class HantroChainTests(unittest.TestCase):
    def test_frame_numbers(self):
        self.assertEqual(h264_frame.predicted(), h264_frame.predicted(1))
        self.assertEqual(hashlib.sha256(h264_frame.predicted()).hexdigest(),
                         "49e62819c6a4fc5c140758f21e1d174f7510f3b166431e355c5b4af3852958e1")
        for index in (-1, 0, 32):
            with self.assertRaises(ValueError):
                h264_frame.predicted(index)
        for index in range(1, 32):
            nal = h264_frame.predicted(index)
            self.assertEqual(nal[:5], bytes([0, 0, 0, 1, 0x41]))
            # Three ue(0) fields precede the four frame_num bits.
            self.assertEqual(nal[5], 0xe0 | ((index % 16) << 1))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("cc"), "requires ffmpeg and cc")
    def test_reference_chain(self):
        stream = h264_frame.headers() + h264_frame.idr()
        stream += b"".join(h264_frame.predicted(i) for i in range(1, 32))
        frames = subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-threads", "1", "-f", "h264", "-i", "-",
             "-threads", "1", "-pix_fmt", "nv12", "-f", "rawvideo", "-"],
            input=stream, stdout=subprocess.PIPE, check=True, timeout=30).stdout
        self.assertEqual(len(frames), 32 * 460800)
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "check"
            subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-I", Path(__file__).parent / "ram", "-x", "c", "-", "-o", binary],
                           input=HOST, text=True, check=True)
            subprocess.run([binary], input=frames, cwd=tmp, check=True, timeout=10)
