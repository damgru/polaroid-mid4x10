"""Replay Hantro request submissions without a media device."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest


HOST = r"""
#include <assert.h>
#include <poll.h>
#include <stdio.h>
#include <stdarg.h>
#include <time.h>
#include "hantro_frame.h"

#define CHECK(test) do { if (!(test)) return 0; } while (0)
#define ioctl fake_ioctl
#define poll fake_poll

enum { VIDEO = 7, REQUEST = 8, DMA = 9 };
enum { OK, STALE, CAPTURE_ERROR, OUTPUT_ERROR, SHORT_FRAME, TIMEOUT, WRONG_SLOT,
       WRAP_SLOT, STALE_SECOND };
#ifdef VIDEO_CHAIN
enum { PICTURES = 32, LAST_FAULT = STALE_SECOND };
#elif defined(VIDEO_PREDICT)
enum { PICTURES = 2, LAST_FAULT = WRONG_SLOT };
#else
enum { PICTURES = 2, LAST_FAULT = TIMEOUT };
#endif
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
        assert(p->nal_ref_idc == 2 && p->frame_num == frame % 16 && !p->idr_pic_id);
        int order = 2 * (int)frame;
        assert(p->top_field_order_cnt == order && p->bottom_field_order_cnt == order);
        assert(p->dec_ref_pic_marking_bit_size == 1);
        expected[0].flags = V4L2_H264_DPB_ENTRY_FLAG_VALID | V4L2_H264_DPB_ENTRY_FLAG_ACTIVE;
        expected[0].fields = V4L2_H264_FRAME_REF;
        expected[0].frame_num = (frame - 1) % 16;
        // The short-term reference has PicNum -1 at the four-bit wrap.
        expected[0].pic_num = frame == 16 ? UINT32_MAX : expected[0].frame_num;
        expected[0].top_field_order_cnt = expected[0].bottom_field_order_cnt = order - 2;
        expected[0].reference_ts = (123456 + (frame - 1) * 40000) * 1000ULL;
        if (fault == OK)
            assert(fwrite(p->dpb, 1, sizeof(p->dpb), stdout) == sizeof(p->dpb));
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
        unsigned slot = PREDICT && !input ? frame % 2 : 0;
        unsigned us = 123456 + frame * 40000;
        if (op == VIDIOC_QBUF) {
            assert(!submitted && !(queued & bit));
            assert(b->index == slot);
            queued |= bit;
            if (input) {
                assert(b->memory == V4L2_MEMORY_MMAP && b->request_fd == REQUEST);
                assert(b->flags == V4L2_BUF_FLAG_REQUEST_FD);
                // Each exported timestamp precedes the next picture's DPB.
                if (PREDICT && fault == OK && frame + 1 < PICTURES) {
                    uint64_t ns = b->timestamp.tv_sec * 1000000000ULL + b->timestamp.tv_usec * 1000ULL;
                    assert(fwrite(&ns, sizeof(ns), 1, stdout) == 1);
                }
                assert(b->timestamp.tv_sec == us / 1000000 && b->timestamp.tv_usec == us % 1000000);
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
                b->index = slot;
                if ((fault == WRONG_SLOT && frame == 1) || (fault == WRAP_SLOT && frame == 16))
                    b->index ^= 1;
                b->timestamp.tv_sec = fault == STALE_SECOND ? 0 : us / 1000000;
                b->timestamp.tv_usec = fault == STALE ? 123456 : us % 1000000;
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
    for (fault = OK; fault <= LAST_FAULT; ++fault) {
        struct v4l2_plane plane = {.length = 500000, .bytesused = 463228};
        struct v4l2_buffer src = {.type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,
            .memory = V4L2_MEMORY_MMAP, .length = 1, .m.planes = &plane};
        streaming = frame = 0;
        configured = queued = submitted = ready = returned = 0;
        // Frame 16 wraps frame_num. Frame 22 is the first after one second.
        unsigned stop = fault == OK ? PICTURES : 1;
        if (fault == WRAP_SLOT)
            stop = 16;
        if (fault == STALE_SECOND)
            stop = 22;
        for (unsigned index = 0; index < PICTURES; ++index) {
            assert(frame == index);
            int dma = DMA + (PREDICT ? index % 2 : 0);
            int ok = decode_frame(VIDEO, REQUEST, dma, HANTRO_CAPTURE, &src, index);
            assert(ok == (index < stop));
            if (!ok) {
                assert(submitted);
                break;
            }
        }
        assert(frame == stop);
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

    def test_reference_chain(self):
        controls = self.replay("-DVIDEO_PREDICT", "-DVIDEO_CHAIN")
        self.assertEqual(len(controls), 31 * (8 + 16 * 32))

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
            return subprocess.check_output([binary], cwd=tmp, timeout=5)

    @unittest.skipUnless(os.getenv("HANTRO_ARM_BUILD"), "requires ARM Linux 7.3.9 lab build")
    def test_driver_reference_lookup(self):
        """Pass the client's short-term DPB to the linked ARM kernel, without DMA."""
        from check_appended import symbols
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import (UC_ARM_REG_R0 as R0, UC_ARM_REG_R1 as R1,
                                       UC_ARM_REG_SP as SP, UC_ARM_REG_LR as LR,
                                       UC_ARM_REG_PC as PC)

        build = Path(os.environ["HANTRO_ARM_BUILD"])
        sym = symbols(build / "vmlinux")
        image = (build / "arch/arm/boot/Image").read_bytes()
        base = sym["_text"]
        self.assertEqual(len(image), sym["_edata"] - base)
        controls = self.replay("-DVIDEO_PREDICT")
        timestamp = int.from_bytes(controls[:8], "little")
        dpb = controls[8:]
        self.assertEqual(len(dpb), 16 * 32)
        cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        cpu.mem_map(base, (len(image) + 4095) & ~4095)
        cpu.mem_write(base, image)
        cpu.mem_map(0x10000, 0x10000)

        def put(address, value, size=4):
            cpu.mem_write(address, value.to_bytes(size, "little"))

        # ARMv7 offsets for the lab configuration. The only substituted
        # functions are the IRQ spin locks protecting the ready list.
        ctx, m2m, src, ref, dst = 0x10000, 0x12000, 0x13000, 0x14000, 0x15000
        queue = m2m + 20
        put(ctx + 0x4c, m2m)
        put(ctx + 0x120, 0x18000)  # NV12 without postprocessing
        put(ctx + 0xa10, 2)  # current picture order count
        put(queue + 0x20, sym["vb2_dma_contig_memops"])
        put(queue + 0x7c, 0x16000)
        put(queue + 0x80, 0x17000)
        put(queue + 0x84, 2)
        put(queue + 0xdc, dst + 712)  # only slot 1 is queued for capture
        ref_dma, dst_dma = 0x22000000, 0x23000000
        for index, (buf, dma) in enumerate(((ref, ref_dma), (dst, dst_dma))):
            put(0x16000 + index * 4, buf)
            put(buf, queue)
            put(buf + 4, index)
            put(buf + 0x10, 1)
            put(buf + 0x4c, buf + 0x400)
            put(buf + 0x410, dma)

        visited = set()

        def trace(cpu, address, size, data):
            visited.add(address)
            if address in (sym["_raw_spin_lock_irqsave"], sym["_raw_spin_unlock_irqrestore"]):
                cpu.reg_write(R0, 0)
                cpu.reg_write(PC, cpu.reg_read(LR))

        cpu.hook_add(UC_HOOK_CODE, trace)

        def call(name, arg0, arg1):
            cpu.reg_write(SP, 0x1fff0)
            cpu.reg_write(LR, 0x1f000)
            cpu.reg_write(R0, arg0)
            cpu.reg_write(R1, arg1)
            cpu.emu_start(sym[name], 0x1f000, count=1000)
            self.assertEqual(cpu.reg_read(PC), 0x1f000)
            return cpu.reg_read(R0)

        for case in ("match", "nanosecond", "high-word", "uncopied", "removed", "inactive"):
            with self.subTest(case=case):
                visited.clear()
                cpu.mem_write(ctx + 0x738, dpb)
                if case == "inactive":
                    put(ctx + 0x738 + 28, 1)
                put(0x17000, 2 if case == "removed" else 3)
                delta = {"nanosecond": 1, "high-word": 1 << 32}.get(case, 0)
                put(src + 24, timestamp + delta, 8)
                call("v4l2_m2m_buf_copy_metadata", src, ref)
                if case == "uncopied":
                    put(ref + 0x48, 0, 1)
                result = call("hantro_h264_get_ref_buf", ctx, 0)
                self.assertEqual(result, ref_dma if case == "match" else dst_dma)
                self.assertEqual(sym["vb2_find_buffer"] in visited, case != "inactive")
                self.assertEqual(sym["v4l2_m2m_next_buf"] in visited, case != "match")
                self.assertIn(sym["vb2_dc_cookie"], visited)

        # Replay each actual output timestamp and its dependent P picture.
        # The previous capture remains available while the other slot is queued.
        records = self.replay("-DVIDEO_PREDICT", "-DVIDEO_CHAIN")
        stride = 8 + len(dpb)
        self.assertEqual(len(records), 31 * stride)
        put(0x17000, 3)
        buffers = (ref, dst)
        for index in range(1, 32):
            with self.subTest(picture=index):
                visited.clear()
                offset = (index - 1) * stride
                previous = (index - 1) % 2
                put(ctx + 0xa10, 2 * index)
                put(queue + 0xdc, buffers[index % 2] + 712)
                cpu.mem_write(src + 24, records[offset:offset + 8])
                call("v4l2_m2m_buf_copy_metadata", src, buffers[previous])
                cpu.mem_write(ctx + 0x738, records[offset + 8:offset + stride])
                result = call("hantro_h264_get_ref_buf", ctx, 0)
                self.assertEqual(result, (ref_dma, dst_dma)[previous])
                self.assertIn(sym["vb2_find_buffer"], visited)
                self.assertNotIn(sym["v4l2_m2m_next_buf"], visited)
                self.assertIn(sym["vb2_dc_cookie"], visited)
