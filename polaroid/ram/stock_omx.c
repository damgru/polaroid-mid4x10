// Fixed API 22 byte-buffer probe. Correlate with decoder IRQs separately.
#include <media/NdkMediaCodec.h>
#include <media/NdkMediaFormat.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "stock_omx_frames.h"

#ifdef HANTRO_IDR
#include "hantro_pixels.h"
#ifdef OMX_GLES
static uint8_t decoded[VISIBLE];
static int decoded_planar;
extern void render_video(const uint8_t *frame, int planar);
#endif
enum { COUNT = 1 };
#define RESULT "640x480 H264 IDR YUV PTS EOS verified"
#else
#define RESULT "320x192 H264 4/4 Y PTS EOS verified"
enum { WIDTH = 320, HEIGHT = 192, COUNT = 4 };
#endif
static const char component[] = "OMX.rk.video_decoder.avc";

static int64_t pts(int frame)
{
    return 1000000 + frame * 100000;
}

static int submit(AMediaCodec *codec, size_t index, int frame)
{
    if (frame == COUNT)
        return AMediaCodec_queueInputBuffer(codec, index, 0, 0, pts(frame),
                                            AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM);
    size_t capacity = 0;
    uint8_t *input = AMediaCodec_getInputBuffer(codec, index, &capacity);
    if (!input || capacity < sizes[frame]) {
        dprintf(1, "OMX input capacity=%u\n", (unsigned)capacity);
        return -1;
    }
    memcpy(input, frames[frame], sizes[frame]);
    return AMediaCodec_queueInputBuffer(codec, index, 0, sizes[frame], pts(frame), 0);
}

static int verify(AMediaCodec *codec, size_t index, int frame, const AMediaCodecBufferInfo *info)
{
    if (frame >= COUNT || info->presentationTimeUs != pts(frame))
        return 21;
    AMediaFormat *format = AMediaCodec_getOutputFormat(codec);
    if (!format)
        return 22;
    int32_t w = 0, h = 0, color = 0, stride = 0;
    AMediaFormat_getInt32(format, "width", &w);
    AMediaFormat_getInt32(format, "height", &h);
    AMediaFormat_getInt32(format, "color-format", &color);
    if (!AMediaFormat_getInt32(format, "stride", &stride) &&
        info->size == WIDTH * HEIGHT * 3 / 2)
        stride = WIDTH;
#ifdef HANTRO_IDR
    int32_t slice = HEIGHT;
    AMediaFormat_getInt32(format, "slice-height", &slice);
#endif
    AMediaFormat_delete(format);
    // Only the linear Y plane is shared by OMX YUV420Planar and SemiPlanar.
    if (w != WIDTH || h != HEIGHT || (color != 19 && color != 21) ||
        stride < WIDTH || stride > info->size / HEIGHT) {
        dprintf(1, "OMX layout w=%d h=%d color=%d stride=%d bytes=%d\n",
                w, h, color, stride, info->size);
        return 23;
    }
    // Through API 35 the NDK documents offset and getOutputBuffer out_size
    // as unreliable. Use the returned data pointer and BufferInfo.size.
    size_t unused = 0;
    const uint8_t *y = AMediaCodec_getOutputBuffer(codec, index, &unused);
    if (!y)
        return 24;
#ifdef HANTRO_IDR
    if (stride != WIDTH || (slice && slice != HEIGHT) || info->size != VISIBLE)
        return 23;
    if (!valid_tiles(y, info->size, color == 19))
        return 25;
#ifdef OMX_GLES
    // The buffer belongs to MediaCodec. Retain only the validated visible frame.
    memcpy(decoded, y, VISIBLE);
    decoded_planar = color == 19;
#endif
    return 0;
#else
    for (int row = 0; row < HEIGHT; ++row) {
        for (int col = 0; col < WIDTH; ++col) {
            int tile = (col >= WIDTH / 2) + 2 * (row >= HEIGHT / 2);
            if (y[row * stride + col] != 32 + 48 * ((frame + tile) % 4))
                return 25;
        }
    }
    return 0;
#endif
}

static int pump(AMediaCodec *codec)
{
    int sent = 0, received = 0;
    struct timespec start, now;
    if (clock_gettime(CLOCK_MONOTONIC, &start))
        return 10;
    for (;;) {
        if (clock_gettime(CLOCK_MONOTONIC, &now) || now.tv_sec - start.tv_sec >= 10)
            return 11;
        if (sent <= COUNT) {
            ssize_t index = AMediaCodec_dequeueInputBuffer(codec, 0);
            if (index >= 0) {
                if (submit(codec, index, sent))
                    return 12;
                ++sent;
            } else if (index != AMEDIACODEC_INFO_TRY_AGAIN_LATER) {
                return 13;
            }
        }
        AMediaCodecBufferInfo info = {0};
        ssize_t index = AMediaCodec_dequeueOutputBuffer(codec, &info, 10000);
        if (index == AMEDIACODEC_INFO_TRY_AGAIN_LATER ||
            index == AMEDIACODEC_INFO_OUTPUT_BUFFERS_CHANGED ||
            index == AMEDIACODEC_INFO_OUTPUT_FORMAT_CHANGED)
            continue;
        if (index < 0)
            return 14;
        int status = 0;
        if (info.size < 0 || (info.flags & AMEDIACODEC_BUFFER_FLAG_CODEC_CONFIG))
            status = 15;
        else if (info.size) {
            status = received >= sent ? 16 : verify(codec, index, received, &info);
            ++received;
        }
        if (AMediaCodec_releaseOutputBuffer(codec, index, false))
            return 17;
        if (status)
            return status;
        if (info.flags & AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM)
            return sent == COUNT + 1 && received == COUNT ? 0 : 18;
    }
}

static int decode(void)
{
    AMediaCodec *codec = AMediaCodec_createCodecByName(component);
    if (!codec)
        return 2;
    int status = 3;
    AMediaFormat *format = AMediaFormat_new();
    if (format) {
        AMediaFormat_setString(format, "mime", "video/avc");
        AMediaFormat_setInt32(format, "width", WIDTH);
        AMediaFormat_setInt32(format, "height", HEIGHT);
#ifdef HANTRO_IDR
        AMediaFormat_setInt32(format, "max-input-size", WIDTH * HEIGHT * 2);
#endif
        AMediaFormat_setBuffer(format, "csd-0", sps, sizeof(sps));
        AMediaFormat_setBuffer(format, "csd-1", pps, sizeof(pps));
        status = AMediaCodec_configure(codec, format, NULL, NULL, 0) ? 4 : 0;
        AMediaFormat_delete(format);
        if (!status) {
            if (AMediaCodec_start(codec))
                status = 5;
            else {
                status = pump(codec);
                if (AMediaCodec_stop(codec) && !status)
                    status = 6;
            }
        }
    }
    if (AMediaCodec_delete(codec) && !status)
        status = 7;
    return status;
}

#ifndef HOST_TEST
void _start(void)
{
    // A synchronous Binder call can stall even outside the dequeue loop.
    if (signal(SIGALRM, SIG_DFL) == SIG_ERR)
        _exit(1);
    alarm(20);
#ifdef BINDER_POOL
    extern void start_pool(void);
    start_pool();
    dprintf(1, "OMX Binder pool started\n");
#endif
    int status = decode();
#ifdef OMX_GLES
    if (!status)
        render_video(decoded, decoded_planar);
#endif
    if (status)
        dprintf(1, "OMX FAIL stage=%d\n", status);
    else if (dprintf(1, "%s " RESULT "\n", component) < 0)
        status = 8;
    _exit(status);
}
#endif
