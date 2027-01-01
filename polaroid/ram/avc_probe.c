// QEMU-only software H.264 decode directly into the Android NV12 gralloc mapping.
#include <fcntl.h>
#include <hardware/gralloc.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>
#include "ih264_typedefs.h"
#include "ih264d.h"
#include "hantro_pixels.h"

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "AVC failure line %d: %s\n", __LINE__, #test); return 0; \
} } while (0)

enum { W = 640, H = 480 };

static void *allocate(void *ctx, WORD32 alignment, WORD32 bytes)
{
    void *ptr = NULL;
    return posix_memalign(&ptr, alignment, bytes) ? NULL : ptr;
}

static void release(void *ctx, void *ptr)
{
    free(ptr);
}

static int layout(struct android_ycbcr view)
{
    CHECK(view.y && view.cb && view.chroma_step == 2 && view.ystride == W && view.cstride == W);
    CHECK((uint8_t *)view.cr == (uint8_t *)view.cb + 1);
    return 1;
}

static int decode(iv_obj_t *codec, struct android_ycbcr view, unsigned index)
{
    CHECK(layout(view));
    char path[32];
    snprintf(path, sizeof(path), "/predicted-%u.h264", index);
    int input = open(index ? path : "/baseline.h264", O_RDONLY);
    struct stat st;
    CHECK(input >= 0 && fstat(input, &st) == 0 && st.st_size > 0 && st.st_size < 1024 * 1024);
    void *data = calloc(1, st.st_size + 64);
    CHECK(data && read(input, data, st.st_size) == st.st_size);
    close(input);
    ivd_video_decode_ip_t frame = {
        .u4_size = sizeof(frame), .e_cmd = IVD_CMD_VIDEO_DECODE, .pv_stream_buffer = data, .u4_ts = index * 40000,
        .u4_num_Bytes = st.st_size, .s_out_buffer = {
            .u4_num_bufs = 2, .pu1_bufs = {view.y, view.cb}, .u4_min_out_buf_size = {W * H, W * H / 2}
        }
    };
    ivd_video_decode_op_t result = {.u4_size = sizeof(result)};
    int status = ih264d_api_function(codec, &frame, &result);
    if (status != IV_SUCCESS || !result.u4_output_present)
        dprintf(1, "AVC status %d error %x consumed %u\n", status, result.u4_error_code,
                result.u4_num_bytes_consumed);
    CHECK(status == IV_SUCCESS && result.u4_output_present && result.u4_error_code == 0);
    CHECK(result.u4_num_bytes_consumed == st.st_size);
    CHECK(result.u4_pic_wd == W && result.u4_pic_ht == H);
    CHECK(result.u4_frame_decoded_flag && result.u4_ts == frame.u4_ts);
    free(data);
    return 1;
}

static int playback(unsigned count)
{
    ih264d_create_ip_t create = {.s_ivd_create_ip_t = {
        .u4_size = sizeof(create), .e_cmd = IVD_CMD_CREATE, .e_output_format = IV_YUV_420SP_UV,
        .pf_aligned_alloc = allocate, .pf_aligned_free = release
    }};
    ih264d_create_op_t created = {.s_ivd_create_op_t.u4_size = sizeof(created)};
    CHECK(ih264d_api_function(NULL, &create, &created) == IV_SUCCESS);
    iv_obj_t *codec = created.s_ivd_create_op_t.pv_handle;
    CHECK(codec);
    codec->pv_fxns = ih264d_api_function;
    codec->u4_size = sizeof(*codec);
    ivd_ctl_set_config_ip_t config = {
        .u4_size = sizeof(config), .e_cmd = IVD_CMD_VIDEO_CTL, .e_sub_cmd = IVD_CMD_CTL_SETPARAMS,
        .e_frm_skip_mode = IVD_SKIP_NONE, .e_frm_out_mode = IVD_DECODE_FRAME_OUT,
        .e_vid_dec_mode = IVD_DECODE_FRAME, .u4_disp_wd = W
    };
    ivd_ctl_set_config_op_t configured = {.u4_size = sizeof(configured)};
    CHECK(ih264d_api_function(codec, &config, &configured) == IV_SUCCESS);
    const hw_module_t *module = NULL;
    CHECK(hw_get_module(GRALLOC_HARDWARE_MODULE_ID, &module) == 0 && module);
    alloc_device_t *allocator = NULL;
    CHECK(gralloc_open(module, &allocator) == 0 && allocator);
    const gralloc_module_t *hal = (const gralloc_module_t *)module;
    int usage = GRALLOC_USAGE_SW_WRITE_OFTEN | GRALLOC_USAGE_SW_READ_OFTEN | GRALLOC_USAGE_HW_TEXTURE;
    buffer_handle_t handle;
    int stride;
    CHECK(allocator->alloc(allocator, W, H, HAL_PIXEL_FORMAT_YCbCr_420_888, usage, &handle, &stride) == 0);
    for (unsigned index = 0; index < count; ++index) {
        struct android_ycbcr view;
        CHECK(hal->lock_ycbcr(hal, handle, GRALLOC_USAGE_SW_WRITE_OFTEN, 0, 0, W, H, &view) == 0);
        CHECK(decode(codec, view, index));
        CHECK(hal->unlock(hal, handle) == 0);
        CHECK(hal->lock_ycbcr(hal, handle, GRALLOC_USAGE_SW_READ_OFTEN, 0, 0, W, H, &view) == 0);
        CHECK(layout(view));
        CHECK(chain_planes(view.y, view.cb, 0, 0, index));
        CHECK(hal->unlock(hal, handle) == 0);
    }
    CHECK(allocator->free(allocator, handle) == 0);
    ivd_delete_ip_t destroy = {.u4_size = sizeof(destroy), .e_cmd = IVD_CMD_DELETE};
    ivd_delete_op_t destroyed = {.u4_size = sizeof(destroyed)};
    CHECK(ih264d_api_function(codec, &destroy, &destroyed) == IV_SUCCESS);
    CHECK(gralloc_close(allocator) == 0);
    if (count == 32)
        dprintf(1, "AOSP libavc verified 32 H264 pictures and timestamps in gralloc NV12\n");
    dprintf(1, "AOSP libavc decoded 640x480 H264 to gralloc NV12\n");
    return 1;
}

int avc_ready(void)
{
    return playback(1);
}

int avc_chain_ready(void)
{
    return playback(32);
}
