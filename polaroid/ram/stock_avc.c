// Fixed synthetic input. No camera, display, files, network or Binder.
#include <stdint.h>
#include <stdlib.h>
#include <unistd.h>
#include "ih264_typedefs.h"
#include "ih264d.h"
#include "frames.h"

#ifdef MOTION
#include <stdio.h>
#include <time.h>
#include <zlib.h>
#else
enum { WIDTH = 320, HEIGHT = 192, COUNT = 4 };
#endif
enum { LUMA = WIDTH * HEIGHT };
static uint8_t pixels[LUMA * 3 / 2];

#ifdef PANEL
#include "stock_panel.h"
#endif

static void *allocate(void *ctx, WORD32 alignment, WORD32 bytes)
{
    (void)ctx;
    void *ptr = NULL;
    return bytes <= 0 || posix_memalign(&ptr, alignment, bytes) ? NULL : ptr;
}

static void release(void *ctx, void *ptr)
{
    (void)ctx;
    free(ptr);
}

static int verify(unsigned index)
{
#ifdef MOTION
    return crc32(0, pixels, sizeof(pixels)) == checks[index];
#else
    unsigned offset = 0;
    for (unsigned plane = 0; plane < 3; ++plane) {
        unsigned w = plane ? WIDTH / 2 : WIDTH;
        unsigned h = plane ? HEIGHT / 2 : HEIGHT;
        for (unsigned y = 0; y < h; ++y)
            for (unsigned x = 0; x < w; ++x) {
                unsigned quadrant = (y >= h / 2) * 2 + (x >= w / 2);
                if (pixels[offset++] != 32 + 48 * ((index + plane + quadrant) % 4))
                    return 0;
            }
    }
    return offset == sizeof(pixels);
#endif
}

static int decode(void)
{
#ifdef NV12
    const IV_COLOR_FORMAT_T format = IV_YUV_420SP_UV;
#else
    const IV_COLOR_FORMAT_T format = IV_YUV_420P;
#endif
    ih264d_create_ip_t create = {.s_ivd_create_ip_t = {
        .u4_size = sizeof(create), .e_cmd = IVD_CMD_CREATE, .e_output_format = format,
        .pf_aligned_alloc = allocate, .pf_aligned_free = release
    }};
    ih264d_create_op_t created = {.s_ivd_create_op_t.u4_size = sizeof(created)};
    if (ih264d_api_function(NULL, &create, &created) != IV_SUCCESS)
        return 1;
    iv_obj_t *codec = created.s_ivd_create_op_t.pv_handle;
    if (!codec)
        return 2;
    codec->pv_fxns = ih264d_api_function;
    codec->u4_size = sizeof(*codec);
    ivd_ctl_set_config_ip_t config = {
        .u4_size = sizeof(config), .e_cmd = IVD_CMD_VIDEO_CTL, .e_sub_cmd = IVD_CMD_CTL_SETPARAMS,
        .e_frm_skip_mode = IVD_SKIP_NONE, .e_frm_out_mode = IVD_DECODE_FRAME_OUT,
        .e_vid_dec_mode = IVD_DECODE_FRAME, .u4_disp_wd = WIDTH
    };
    ivd_ctl_set_config_op_t configured = {.u4_size = sizeof(configured)};
    if (ih264d_api_function(codec, &config, &configured) != IV_SUCCESS)
        return 3;
#ifdef MOTION
    ih264d_ctl_set_num_cores_ip_t threads = {
        .u4_size = sizeof(threads), .e_cmd = IVD_CMD_VIDEO_CTL,
        .e_sub_cmd = (IVD_CONTROL_API_COMMAND_TYPE_T)IH264D_CMD_CTL_SET_NUM_CORES,
        .u4_num_cores = CORES
    };
    ih264d_ctl_set_num_cores_op_t count = {.u4_size = sizeof(count)};
    if (ih264d_api_function(codec, &threads, &count) != IV_SUCCESS || count.u4_error_code)
        return 9;
#ifdef PANEL
    long long render_ns = 0;
    unsigned over_budget = 0;
#endif
    long long decode_ns = 0;
    struct timespec begin, end, before, after;
    if (clock_gettime(CLOCK_MONOTONIC, &begin))
        return 6;
#endif
    for (unsigned i = 0; i < COUNT; ++i) {
        ivd_video_decode_ip_t frame = {
            .u4_size = sizeof(frame), .e_cmd = IVD_CMD_VIDEO_DECODE, .pv_stream_buffer = frames[i],
            .u4_num_Bytes = sizes[i], .s_out_buffer = {
#ifdef NV12
                .u4_num_bufs = 2, .pu1_bufs = {pixels, pixels + LUMA},
                .u4_min_out_buf_size = {LUMA, LUMA / 2}
#else
                .u4_num_bufs = 3, .pu1_bufs = {pixels, pixels + LUMA, pixels + LUMA * 5 / 4},
                .u4_min_out_buf_size = {LUMA, LUMA / 4, LUMA / 4}
#endif
            }
        };
        ivd_video_decode_op_t result = {.u4_size = sizeof(result)};
#ifdef MOTION
        if (clock_gettime(CLOCK_MONOTONIC, &before))
            return 6;
#endif
        if (ih264d_api_function(codec, &frame, &result) != IV_SUCCESS ||
            !result.u4_output_present || result.u4_error_code ||
            result.u4_num_bytes_consumed != sizes[i] ||
            result.u4_pic_wd != WIDTH || result.u4_pic_ht != HEIGHT)
            return 10 + i;
#ifdef MOTION
        if (clock_gettime(CLOCK_MONOTONIC, &after))
            return 7;
        long long frame_ns = (after.tv_sec - before.tv_sec) * 1000000000LL + after.tv_nsec - before.tv_nsec;
        decode_ns += frame_ns;
#ifdef PANEL
        if (!render() || clock_gettime(CLOCK_MONOTONIC, &before))
            return 70;
        long long cost = (before.tv_sec - after.tv_sec) * 1000000000LL + before.tv_nsec - after.tv_nsec;
        render_ns += cost;
        over_budget += frame_ns + cost > 1000000000LL / 30;
        if (!check_panel(i))
            return 160 + i;
#endif
#endif
        if (!verify(i))
            return 100 + i;
    }
#ifdef MOTION
    if (clock_gettime(CLOCK_MONOTONIC, &end))
        return 7;
    long long us = (end.tv_sec - begin.tv_sec) * 1000000LL + (end.tv_nsec - begin.tv_nsec) / 1000;
    if (us <= 0 || decode_ns <= 0 ||
        dprintf(1, "cores=%d decode_us=%lld including_crc_us=%lld\n", CORES, decode_ns / 1000, us) < 0)
        return 8;
#endif
#ifdef PANEL
    if (render_ns <= 0 ||
        dprintf(1, "XRGB8888 1024x600 render_us=%lld combined_us=%lld over_30fps_budget=%u\n",
                render_ns / 1000, (render_ns + decode_ns) / 1000, over_budget) < 0)
        return 8;
#endif
    ivd_delete_ip_t destroy = {.u4_size = sizeof(destroy), .e_cmd = IVD_CMD_DELETE};
    ivd_delete_op_t destroyed = {.u4_size = sizeof(destroyed)};
    return ih264d_api_function(codec, &destroy, &destroyed) == IV_SUCCESS ? 0 : 4;
}

void _start(void)
{
    int status = decode();
#ifdef NV12
    static const char ok[] = "ARM32 libavc H264 60/60 " DIMENSIONS " NV12 CRC verified\n";
#elif defined(MOTION)
    static const char ok[] = "ARM32 libavc H264 60/60 " DIMENSIONS " CRC verified\n";
#else
    static const char ok[] = "ARM32 libavc H264 4/4 I420 368640 bytes verified\n";
#endif
    if (!status && write(1, ok, sizeof(ok) - 1) != sizeof(ok) - 1)
        status = 5;
    _exit(status);
}
