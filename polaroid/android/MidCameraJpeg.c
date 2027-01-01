// SPDX-License-Identifier: Apache-2.0
#include "MidCameraJpeg.h"
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <jpeglib.h>

enum { WIDTH = 640, HEIGHT = 480, FOOTER = 8 };

struct encoder {
    struct jpeg_compress_struct jpeg;
    struct jpeg_error_mgr errors;
    struct jpeg_destination_mgr dest;
    jmp_buf abort;
    uint8_t cb[8][WIDTH / 2], cr[8][WIDTH / 2];
};

static void failed(j_common_ptr common)
{
    struct encoder *state = (struct encoder *)common;
    longjmp(state->abort, 1);
}

static void noop(j_compress_ptr jpeg)
{
    (void)jpeg;
}

static boolean full(j_compress_ptr jpeg)
{
    failed((j_common_ptr)jpeg);
    return FALSE;
}

static int covers(size_t size, size_t stride, unsigned rows)
{
    return stride >= WIDTH && size >= WIDTH && rows - 1 <= (size - WIDTH) / stride;
}

size_t mid_camera_jpeg(const uint8_t *y, size_t y_size, size_t y_stride,
                       const uint8_t *uv, size_t uv_size, size_t uv_stride,
                       int is_422, int quality, uint8_t *blob, size_t capacity)
{
    if (!blob || capacity < FOOTER || capacity > INT32_MAX) return 0;
    uint8_t *footer = blob + capacity - FOOTER;
    memset(footer, 0, FOOTER);
    if (!y || !uv || (is_422 != 0 && is_422 != 1) || quality < 1 || quality > 100 ||
        !covers(y_size, y_stride, HEIGHT) ||
        !covers(uv_size, uv_stride, is_422 ? HEIGHT : HEIGHT / 2))
        return 0;

    struct encoder *state = calloc(1, sizeof(*state));
    if (!state) return 0;
    j_compress_ptr jpeg = &state->jpeg;
    jpeg->err = jpeg_std_error(&state->errors);
    state->errors.error_exit = failed;
    if (setjmp(state->abort)) {
        jpeg_destroy_compress(jpeg);
        memset(footer, 0, FOOTER);
        free(state);
        return 0;
    }
    jpeg_create_compress(jpeg);
    jpeg->dest = &state->dest;
    state->dest.init_destination = noop;
    state->dest.empty_output_buffer = full;
    state->dest.term_destination = noop;
    state->dest.next_output_byte = blob;
    // Allow exact fits even when libjpeg calls empty_output_buffer on the
    // last byte. The reserved footer is overwritten before every return.
    state->dest.free_in_buffer = capacity;
    jpeg->image_width = WIDTH;
    jpeg->image_height = HEIGHT;
    jpeg->input_components = 3;
    jpeg->in_color_space = JCS_YCbCr;
    jpeg_set_defaults(jpeg);
    jpeg->raw_data_in = TRUE;
    jpeg->comp_info[0].v_samp_factor = is_422 ? 1 : 2;
    jpeg_set_quality(jpeg, quality, TRUE);
    jpeg_start_compress(jpeg, TRUE);

    const unsigned lines = is_422 ? 8 : 16;
    JSAMPROW luma[16], cb[8], cr[8];
    JSAMPARRAY planes[] = {luma, cb, cr};
    for (unsigned top = 0; top < HEIGHT; top += lines) {
        for (unsigned i = 0; i < lines; ++i)
            luma[i] = (JSAMPROW)(y + (top + i) * y_stride);
        for (unsigned i = 0; i < 8; ++i) {
            const uint8_t *src = uv + (top / lines * 8 + i) * uv_stride;
            cb[i] = state->cb[i];
            cr[i] = state->cr[i];
            for (unsigned x = 0; x < WIDTH / 2; ++x) {
                cb[i][x] = src[2 * x];
                cr[i][x] = src[2 * x + 1];
            }
        }
        if (jpeg_write_raw_data(jpeg, planes, lines) != lines)
            failed((j_common_ptr)jpeg);
    }
    jpeg_finish_compress(jpeg);
    size_t written = capacity - state->dest.free_in_buffer;
    jpeg_destroy_compress(jpeg);
    free(state);
    if (written > capacity - FOOTER) {
        memset(footer, 0, FOOTER);
        return 0;
    }
    // CameraBlobId.JPEG and blobSizeBytes are two int32s on Android ARM.
    const int32_t fields[] = {0xff, (int32_t)written};
    memcpy(footer, fields, sizeof(fields));
    return written;
}
