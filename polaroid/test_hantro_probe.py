"""Check the RK3126 decoder identity and NV12 contract without a physical VPU."""
import os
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

static void identity(void)
{
    struct media_device_info media = {
        .driver = "hantro-vpu", .bus_info = "platform:10106000.video-codec",
    };
    struct v4l2_capability cap = {
        .driver = "hantro-vpu", .bus_info = "platform:10106000.video-codec",
        .card = "polaroid,midb147pce51-vdpu-dec",
    };
    assert(board_decoder(&media, &cap));
    media.bus_info[13] = '4';
    assert(!board_decoder(&media, &cap));
    cap.bus_info[13] = '4';
    assert(!board_decoder(&media, &cap));  // same bus, wrong unit
    media.bus_info[13] = '6';
    assert(!board_decoder(&media, &cap));
    cap.bus_info[13] = '6';
    assert(board_decoder(&media, &cap));
    media.driver[0] = 'x';
    assert(!board_decoder(&media, &cap));
    media.driver[0] = 'h';
    cap.driver[0] = 'x';
    assert(!board_decoder(&media, &cap));
    cap.driver[0] = 'h';
    cap.card[sizeof("polaroid,midb147pce51-vdpu-dec") - 1] = 'x';
    assert(!board_decoder(&media, &cap));
}

int main(void)
{
    identity();
    _Static_assert(VISIBLE == 460800 && HANTRO_CAPTURE == 537632, "RK3126 buffer layout");
    static uint8_t data[HANTRO_CAPTURE + 1];
    assert(fread(data, 1, VISIBLE, stdin) == VISIBLE && getchar() == EOF);
    assert(decoded_idr(data, HANTRO_CAPTURE));
    assert(!decoded_idr(NULL, HANTRO_CAPTURE));
    assert(!decoded_idr(data, 0));
    assert(!decoded_idr(data, VISIBLE));
    assert(!decoded_idr(data, HANTRO_CAPTURE - 1));
    assert(!decoded_idr(data, HANTRO_CAPTURE + 1));
    memset(data + VISIBLE, 0xa5, HANTRO_CAPTURE - VISIBLE);
    assert(decoded_idr(data, HANTRO_CAPTURE));
    const unsigned positions[] = {0, 16, WIDTH * 160, WIDTH * HEIGHT - 1,
                                  WIDTH * HEIGHT, WIDTH * HEIGHT + 1, VISIBLE - 2, VISIBLE - 1};
    for (unsigned i = 0; i < sizeof(positions) / sizeof(*positions); ++i) {
        data[positions[i]] ^= 1;
        assert(!decoded_idr(data, HANTRO_CAPTURE));
        data[positions[i]] ^= 1;
    }
    assert(decoded_idr(data, HANTRO_CAPTURE));
    memset(data + WIDTH * HEIGHT, 80, WIDTH * HEIGHT / 4);
    memset(data + WIDTH * HEIGHT * 5 / 4, 160, WIDTH * HEIGHT / 4);
    assert(valid_tiles(data, VISIBLE, 1));
    assert(!decoded_idr(data, HANTRO_CAPTURE));
    data[VISIBLE - 1] ^= 1;
    assert(!valid_tiles(data, VISIBLE, 1));
    return 0;
}
"""


class HantroProbeTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc") and shutil.which("ffmpeg"), "requires cc and ffmpeg")
    def test_board_and_decoded_idr(self):
        frame = subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-threads", "1", "-f", "h264", "-i", "pipe:0",
             "-pix_fmt", "nv12", "-threads", "1", "-f", "rawvideo", "pipe:1"],
            input=h264_frame.headers() + h264_frame.idr(), stdout=subprocess.PIPE,
            check=True, timeout=30).stdout
        self.assertEqual(len(frame), 640 * 480 * 3 // 2)
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "check"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-I", Path(__file__).parent / "ram", "-x", "c", "-", "-o", binary],
                           input=HOST, text=True, check=True)
            subprocess.run([binary], input=frame, cwd=tmp, check=True, timeout=5)

    @unittest.skipUnless(all(os.getenv(k) for k in ("AVC_AOSP", "AVC_OUT")),
                         "requires API 22 sysroot and Binder libraries")
    def test_stock_fixture(self):
        from android.build_stock_omx import build, idr_assets

        assets = idr_assets()
        self.assertEqual(assets["sps"] + assets["pps"], h264_frame.headers())
        with tempfile.TemporaryDirectory() as tmp:
            args = Path(os.environ["AVC_AOSP"]), Path(os.environ["AVC_OUT"]), Path(tmp) / "stock"
            with self.assertRaises(ValueError):
                build(*args, hantro_idr=True)
            with self.assertRaisesRegex(ValueError, "requires --hantro-idr"):
                build(*args, pool=True, gles=True)
            binary = build(*args, pool=True, hantro_idr=True)
            self.assertEqual(binary.read_bytes().count(h264_frame.idr()), 1)
            self.assertNotIn(b"libGLESv2.so", binary.read_bytes())
            rendered = build(*args[:2], Path(tmp) / "render", pool=True, hantro_idr=True, gles=True)
            blob = rendered.read_bytes()
            self.assertEqual(blob.count(h264_frame.idr()), 1)
            for name in (b"libEGL.so", b"libGLESv2.so", b"libmediandk.so"):
                self.assertIn(name, blob)

    @unittest.skipUnless(all(os.getenv(k) for k in ("AVC_AOSP", "AVC_PRODUCT", "AVC_KERNEL")),
                         "requires the AOSP 17 product and ARM virt kernel")
    def test_virt_has_no_board_decoder(self):
        from android.build_hantro_probe import build
        from test_stock_avc import boot

        with self.assertRaises(ValueError):
            build(Path("."), Path("."), Path("."), pair=True, predict=True)
        for mode in ("single", "pair", "predict", "chain"):
            pair, predict, chain = mode == "pair", mode == "predict", mode == "chain"
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                binary = build(Path(os.environ["AVC_AOSP"]), Path(os.environ["AVC_PRODUCT"]),
                               Path(tmp) / "probe", pair=pair, predict=predict, chain=chain)
                blob = binary.read_bytes()
                self.assertEqual(blob.count(h264_frame.idr()), 1)
                self.assertEqual(blob.count(h264_frame.idr(1)), int(pair))
                self.assertEqual(b"two NV12 frames verified" in blob, pair)
                self.assertEqual(blob.count(h264_frame.predicted()), int(predict or chain))
                self.assertEqual(b"referenced P picture verified" in blob, predict)
                self.assertEqual(b"32 NV12 pictures verified" in blob, chain)
                if chain:
                    sequence = h264_frame.idr() + b"".join(h264_frame.predicted(i) for i in range(1, 32))
                    self.assertEqual(blob.count(sequence), 1)
                for forbidden in (b"/visl.ko", b"/frame-", b"/idr.bin", b"finit_module"):
                    self.assertNotIn(forbidden, blob)
                log = boot(binary)
            self.assertIn(b"V4L2 failure line", log)
            self.assertIn(b": *media >= 0", log)
            self.assertIn(b"Android child failed", log)
            self.assertNotIn(b"Android child exited cleanly", log)
            self.assertNotIn(b"NV12 bytes verified", log)


if __name__ == "__main__":
    unittest.main()
