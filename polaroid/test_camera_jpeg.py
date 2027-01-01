"""Exercise the camera encoder's allocation and stride contract with libjpeg."""
from pathlib import Path
import subprocess
import tempfile
import unittest


HARNESS = r"""
#include <assert.h>
#include <string.h>
#include "MidCameraJpeg.h"

int camera_jpeg_probe(const uint8_t *, const uint8_t *, int);

enum { W = 640, H = 480, CAP = 512 * 1024 };
static uint8_t y[W * H], uv[W * H], py[(W + 7) * H], puv[(W + 9) * H];
static uint8_t reference[CAP], out[CAP + 2];

static void check(int fmt)
{
    size_t rows = fmt ? H : H / 2;
    size_t ys = (H - 1) * (W + 7) + W, us = (rows - 1) * (W + 9) + W;
    assert(camera_jpeg_probe(y, uv, fmt));
    size_t n = mid_camera_jpeg(y, sizeof(y), W, uv, rows * W, W, fmt, 95, reference, CAP);
    assert(n && n <= CAP - 8);
    uint8_t *dst = out + 1;
    memset(out, 0xab, sizeof(out));
    assert(mid_camera_jpeg(py, ys, W + 7, puv, us, W + 9, fmt, 95, dst, n + 8) == n);
    assert(!memcmp(reference, dst, n));
    assert(!memcmp(reference + CAP - 8, dst + n, 8));
    assert(out[0] == 0xab && dst[n + 8] == 0xab);
    const size_t capacities[] = {7, 8, n + 7};
    for (unsigned i = 0; i < 3; ++i) {
        size_t cap = capacities[i];
        memset(out, 0xab, sizeof(out));
        assert(!mid_camera_jpeg(y, sizeof(y), W, uv, rows * W, W, fmt, 95, dst, cap));
        assert(out[0] == 0xab && dst[cap] == 0xab);
        if (cap >= 8) assert(!memcmp(dst + cap - 8, (uint8_t[8]){0}, 8));
    }
    assert(!mid_camera_jpeg(py, ys - 1, W + 7, puv, us, W + 9, fmt, 95, dst, CAP));
    assert(!mid_camera_jpeg(py, ys, W + 7, puv, us - 1, W + 9, fmt, 95, dst, CAP));
    assert(!mid_camera_jpeg(py, ys, W - 1, puv, us, W + 9, fmt, 95, dst, CAP));
    assert(!mid_camera_jpeg(py, ys, W + 7, puv, us, SIZE_MAX, fmt, 95, dst, CAP));
    assert(!mid_camera_jpeg(y, sizeof(y), W, uv, rows * W, W, fmt, 95, dst, INT32_MAX + 1u));
    for (int q = 0; q <= 101; ++q) {
        if (q > 1 && q < 100) continue;
        size_t bytes = mid_camera_jpeg(y, sizeof(y), W, uv, rows * W, W, fmt, q, dst, CAP);
        assert((bytes != 0) == (q == 1 || q == 100));
    }
}

int main(void)
{
    for (unsigned r = 0; r < H; ++r) {
        for (unsigned x = 0; x < W; ++x) {
            y[r * W + x] = r + x;
            uv[r * W + x] = x % 2 ? 192 + x : 64 + r;
        }
        memcpy(py + r * (W + 7), y + r * W, W);
        memcpy(puv + r * (W + 9), uv + r * W, W);
    }
    check(0);
    check(1);
    return 0;
}
"""


BINDER = r"""
#include "camera_binder_jpeg.h"
#include <cassert>
static uint8_t y[640 * 480], uv[640 * 480], blob[MID_CAMERA_JPEG_CAPACITY];

int main() {
    for (unsigned i = 0; i < sizeof(y); ++i) y[i] = i % 255;
    memset(uv, 128, sizeof(uv));
    for (int quality = 70; quality <= 90; quality += 20) {
        size_t n = mid_camera_jpeg(y, sizeof(y), 640, uv, sizeof(uv), 640, 0, quality, blob, sizeof(blob));
        assert(n > 100);
        assert(check_binder_jpeg(blob, sizeof(blob), n, quality));
        assert(matches_binder_preview(blob, n, quality, y, 640, uv, 640));
        y[0] ^= 255;
        assert(!matches_binder_preview(blob, n, quality, y, 640, uv, 640));
        y[0] ^= 255;
        assert(!check_binder_jpeg(blob, sizeof(blob), n, 160 - quality));
        assert(!check_binder_jpeg(blob, sizeof(blob), n + 1, quality));
        assert(!check_binder_jpeg(blob, sizeof(blob) - 1, n, quality));
        blob[sizeof(blob) - 8] ^= 1;
        assert(!check_binder_jpeg(blob, sizeof(blob), n, quality));
        blob[sizeof(blob) - 8] ^= 1;
        // Invalid marker inside an otherwise valid envelope must not abort the client.
        blob[2] = 0xff;
        blob[3] = 0xd8;
        assert(!check_binder_jpeg(blob, sizeof(blob), n, quality));
    }
    size_t n = mid_camera_jpeg(y, sizeof(y), 640, uv, sizeof(uv), 640, 1, 90, blob, sizeof(blob));
    assert(n && !check_binder_jpeg(blob, sizeof(blob), n, 90));
}
"""


class CameraJpeg(unittest.TestCase):
    def test_binder_decoder(self):
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as work:
            subprocess.run(["cc", "-std=c11", "-c", root / "android/MidCameraJpeg.c", "-o", "encoder.o"],
                           cwd=work, check=True)
            subprocess.run([
                "c++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", root / "ram",
                "encoder.o", "-x", "c++", "-", "-ljpeg", "-o", "check",
            ], input=BINDER, text=True, cwd=work, check=True)
            subprocess.run(["./check"], cwd=work, check=True)

    def test_buffers(self):
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as work:
            subprocess.run([
                "cc", "-std=c11", "-D_GNU_SOURCE", "-Wall", "-Wextra", "-Werror",
                "-I", root / "android", root / "android/MidCameraJpeg.c",
                root / "ram/camera_jpeg_probe.c", "-x", "c", "-", "-ljpeg", "-o", "check",
            ], input=HARNESS, text=True, cwd=work, check=True)
            subprocess.run(["./check"], cwd=work, check=True)
