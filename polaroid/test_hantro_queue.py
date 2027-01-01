"""Replay the two actual Hantro request submissions without a media device."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


HOST = r"""
#include <assert.h>
#include <poll.h>
#include <stdarg.h>
#include <time.h>
#include "hantro_frame.h"

#define CHECK(test) do { if (!(test)) return 0; } while (0)
#define ioctl fake_ioctl
#define poll fake_poll

enum { VIDEO = 7, REQUEST = 8, DMA = 9 };
enum { OK, STALE, CAPTURE_ERROR, OUTPUT_ERROR, SHORT_FRAME, TIMEOUT, WRONG_SLOT };
#ifdef VIDEO_PREDICT
enum { PREDICT = 1 };
#else
enum { PREDICT = 0 };
#endif
static unsigned frame, fault, streaming;
static int configured, queued, submitted, ready, returned;

static void check_picture(const struct v4l2_ctrl_h264_decode_params *p)
{
    struct v4l2_h264_dpb_entry expected[V4L2_H264_NUM_DPB_ENTRIES] = {0};
    if (PREDICT && frame) {
        assert(p->flags == V4L2_H264_DECODE_PARAM_FLAG_PFRAME);
        assert(p->nal_ref_idc == 2 && p->frame_num == 1 && !p->idr_pic_id);
        assert(p->top_field_order_cnt == 2 && p->bottom_field_order_cnt == 2);
        assert(p->dec_ref_pic_marking_bit_size == 1);
        expected[0].flags = V4L2_H264_DPB_ENTRY_FLAG_VALID | V4L2_H264_DPB_ENTRY_FLAG_ACTIVE;
        expected[0].fields = V4L2_H264_FRAME_REF;
        expected[0].reference_ts = 123456000;
    } else {
        assert(p->flags == V4L2_H264_DECODE_PARAM_FLAG_IDR_PIC);
        assert(p->nal_ref_idc == 3 && !p->frame_num && p->idr_pic_id == frame);
        assert(p->dec_ref_pic_marking_bit_size == 2);
    }
    assert(!memcmp(p->dpb, expected, sizeof(expected)));
}

static int fake_poll(struct pollfd *fds, nfds_t n, int timeout)
{
    assert(n == 1 && fds->fd == REQUEST && fds->events == POLLPRI && timeout > 0);
    assert(submitted && !ready);
    if (frame && fault == TIMEOUT)
        return 0;
    fds->revents = POLLPRI;
    ready = 1;
    return 1;
}

static int fake_ioctl(int fd, unsigned long op, ...)
{
    va_list args;
    va_start(args, op);
    if (op == VIDIOC_S_EXT_CTRLS) {
        struct v4l2_ext_controls *ctrls = va_arg(args, struct v4l2_ext_controls *);
        assert(fd == VIDEO && !configured && ctrls->count == 4);
        assert(ctrls->request_fd == REQUEST && ctrls->which == V4L2_CTRL_WHICH_REQUEST_VAL);
        for (unsigned i = 0; i < ctrls->count; ++i) {
            struct v4l2_ext_control *item = &ctrls->controls[i];
            if (item->id != V4L2_CID_STATELESS_H264_DECODE_PARAMS)
                continue;
            const struct v4l2_ctrl_h264_decode_params *p = item->ptr;
            assert(item->size == sizeof(*p));
            check_picture(p);
            ++configured;
        }
    } else if (op == VIDIOC_QBUF || op == VIDIOC_DQBUF) {
        struct v4l2_buffer *b = va_arg(args, struct v4l2_buffer *);
        assert(fd == VIDEO && b->length == 1);
        int input = b->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
        assert(input || b->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE);
        int bit = input ? 1 : 2;
        unsigned slot = PREDICT && !input ? frame : 0;
        if (op == VIDIOC_QBUF) {
            assert(!submitted && !(queued & bit));
            assert(b->index == slot);
            queued |= bit;
            if (input) {
                assert(b->memory == V4L2_MEMORY_MMAP && b->request_fd == REQUEST);
                assert(b->flags == V4L2_BUF_FLAG_REQUEST_FD);
                assert(b->timestamp.tv_sec == 0 && b->timestamp.tv_usec == 123456 + frame * 40000);
            } else {
                assert(b->memory == V4L2_MEMORY_DMABUF && !b->flags);
                assert(b->m.planes->m.fd == DMA + (int)slot);
                assert(b->m.planes->length == HANTRO_CAPTURE);
            }
        } else {
            assert(ready && !(returned & bit));
            returned |= bit;
            b->flags = V4L2_BUF_FLAG_DONE;
            b->request_fd = -1;
            if (frame && fault == (input ? OUTPUT_ERROR : CAPTURE_ERROR))
                b->flags |= V4L2_BUF_FLAG_ERROR;
            if (!input) {
                b->index = fault == WRONG_SLOT ? 0 : slot;
                b->timestamp.tv_usec = 123456 + (fault == STALE ? 0 : frame * 40000);
                b->m.planes->bytesused = HANTRO_CAPTURE - (frame && fault == SHORT_FRAME);
            }
        }
    } else if (op == VIDIOC_STREAMON) {
        unsigned type = *va_arg(args, unsigned *);
        assert(fd == VIDEO && !frame && !submitted);
        assert(type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE || type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE);
        unsigned bit = type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE ? 1 : 2;
        assert(!(streaming & bit));
        streaming |= bit;
    } else if (op == MEDIA_REQUEST_IOC_QUEUE) {
        assert(fd == REQUEST && !submitted && configured == 1 && queued == 3 && streaming == 3);
        submitted = 1;
    } else {
        assert(fd == REQUEST && op == MEDIA_REQUEST_IOC_REINIT && returned == 3);
        configured = queued = submitted = ready = returned = 0;
        ++frame;
    }
    va_end(args);
    return 0;
}
"""

MAIN = r"""
int main(void)
{
    for (fault = OK; fault <= (PREDICT ? WRONG_SLOT : TIMEOUT); ++fault) {
        struct v4l2_plane plane = {.length = 500000, .bytesused = 463228};
        struct v4l2_buffer src = {.type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,
            .memory = V4L2_MEMORY_MMAP, .length = 1, .m.planes = &plane};
        streaming = frame = 0;
        configured = queued = submitted = ready = returned = 0;
        assert(decode_frame(VIDEO, REQUEST, DMA, HANTRO_CAPTURE, &src, 0));
        assert(frame == 1);
        int ok = decode_frame(VIDEO, REQUEST, DMA + PREDICT, HANTRO_CAPTURE, &src, 1);
        assert(ok == (fault == OK));
        assert(ok ? frame == 2 : submitted);
    }
    return 0;
}
"""


@unittest.skipUnless(shutil.which("cc"), "requires a C compiler")
class HantroQueueTest(unittest.TestCase):
    def test_request_reuse(self):
        self.replay()

    def test_reference_picture(self):
        self.replay("-DVIDEO_PREDICT")

    def replay(self, *flags):
        ram = Path(__file__).resolve().parent / "ram"
        source = (ram / "video_probe.c").read_text()
        functions = []
        for name in ("controls", "decode_frame"):
            start = source.index(f"static int {name}(")
            functions.append(source[start:source.index("\n}", start) + 2])
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "queue"
            subprocess.run(["cc", *flags, "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-I", ram, "-x", "c", "-", "-o", binary],
                           input="\n".join([HOST, *functions, MAIN]), text=True, check=True)
            subprocess.run([binary], cwd=tmp, check=True, timeout=5)
