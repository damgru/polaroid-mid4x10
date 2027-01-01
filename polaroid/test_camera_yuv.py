"""Check the RK3126 camera conversion against padded Android YCbCr views."""
from pathlib import Path
import subprocess
import tempfile
import unittest


HARNESS = r"""
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

struct android_ycbcr {
    void *y, *cb, *cr;
    size_t ystride, cstride, chroma_step;
    uint32_t reserved[8];
};
#include "MidCameraYuv.h"

static const uint8_t y[4][5] = {
    {1, 2, 3, 4, 99}, {5, 6, 7, 8, 99},
    {9, 10, 11, 12, 99}, {13, 14, 15, 16, 99},
};
static const uint8_t uv[4][6] = {
    {10, 250, 20, 200, 99, 99}, {13, 255, 24, 202, 99, 99},
    {31, 191, 41, 101, 99, 99}, {33, 194, 44, 104, 99, 99},
};
static const uint8_t averaged[2][4] = {{12, 253, 22, 201}, {32, 193, 43, 103}};

enum layout { NV12, NV21, I420 };

static void check_layout(enum layout layout, int is_422)
{
    uint8_t dst[48], expected[48];
    memset(dst, 0xee, sizeof(dst));
    memset(expected, 0xee, sizeof(expected));
    unsigned cb = layout == NV21 ? 1 : 0;
    unsigned cr = layout == I420 ? 8 : layout == NV12 ? 1 : 0;
    struct android_ycbcr out = {
        .y = dst, .cb = dst + 32 + cb, .cr = dst + 32 + cr,
        .ystride = 8, .cstride = layout == I420 ? 4 : 7,
        .chroma_step = layout == I420 ? 1 : 2,
    };
    for (unsigned r = 0; r < 4; ++r)
        memcpy(expected + 8 * r, y[r], 4);
    for (unsigned r = 0; r < 2; ++r) {
        const uint8_t *row = is_422 ? averaged[r] : uv[r];
        for (unsigned c = 0; c < 2; ++c) {
            unsigned off = 32 + r * out.cstride + c * out.chroma_step;
            expected[off + cb] = row[2 * c];
            expected[off + cr] = row[2 * c + 1];
        }
    }
    assert(mid_camera_yuv(y[0], sizeof(y), 5, uv[0], is_422 ? 24 : 12, 6,
                          4, 4, is_422, &out) == 1);
    assert(memcmp(expected, dst, sizeof(dst)) == 0);
}

static void check_invalid(void)
{
    uint8_t dst[48] = {0};
    struct android_ycbcr out = {
        .y = dst, .cb = dst + 32, .cr = dst + 33,
        .ystride = 8, .cstride = 7, .chroma_step = 2,
    };
#define BAD(ys, yp, cs, cp, w, h, mode) \
    assert(mid_camera_yuv(y[0], ys, yp, uv[0], cs, cp, w, h, mode, &out) == 0)
    BAD(20, 5, 24, 6, 0, 4, 1);
    BAD(20, 5, 24, 6, 4, 0, 1);
    BAD(20, 5, 24, 6, 3, 4, 1);
    BAD(20, 5, 24, 6, 4, 3, 1);
    BAD(18, 5, 24, 6, 4, 4, 1);
    BAD(20, 5, 21, 6, 4, 4, 1);
    BAD(20, 5, 9, 6, 4, 4, 0);
    BAD(20, 5, 24, 6, 4, 4, 2);
    BAD(20, SIZE_MAX, 24, 6, 4, 4, 1);
    BAD(20, 5, 24, SIZE_MAX, 4, 4, 1);
    BAD(20, 3, 24, 6, 4, 4, 1);
    BAD(20, 5, 24, 3, 4, 4, 1);
    out.ystride = 3;
    BAD(20, 5, 24, 6, 4, 4, 1);
    out.ystride = 8;
    out.cstride = 3;
    BAD(20, 5, 24, 6, 4, 4, 1);
    out.cb = dst + 33;
    out.cr = dst + 32;
    BAD(20, 5, 24, 6, 4, 4, 0);
    out.chroma_step = 1;
    out.cstride = 1;
    out.cr = dst + 40;
    BAD(20, 5, 24, 6, 4, 4, 0);
    out.cstride = 7;
    out.chroma_step = 0;
    BAD(20, 5, 24, 6, 4, 4, 1);
    out.chroma_step = 3;
    BAD(20, 5, 24, 6, 4, 4, 1);
    for (size_t i = 0; i < sizeof(dst); ++i) assert(!dst[i]);
}

int main(void)
{
    for (int layout = NV12; layout <= I420; ++layout)
        for (int mode = 0; mode < 2; ++mode)
            check_layout(layout, mode);
    check_invalid();
    return 0;
}
"""


class CameraYuvTest(unittest.TestCase):
    def test_padded_planes_and_invalid_inputs(self):
        headers = Path(__file__).resolve().parent / "android"
        with tempfile.TemporaryDirectory() as name:
            binary = Path(name) / "camera_yuv"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", headers,
                            "-x", "c", "-", "-o", binary], input=HARNESS, text=True,
                           cwd=name, check=True)
            subprocess.run([binary], cwd=name, check=True)
