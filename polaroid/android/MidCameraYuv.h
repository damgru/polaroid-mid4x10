// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <stddef.h>
#include <stdint.h>
#include <string.h>

// The caller owns a locked android_ycbcr view covering the requested
// rectangle. Input and output buffers must be distinct. Strides are bytes.
static inline int mid_camera_yuv(const uint8_t *y, size_t y_size, size_t y_stride,
                                 const uint8_t *uv, size_t uv_size, size_t uv_stride,
                                 unsigned width, unsigned height, int is_422,
                                 const struct android_ycbcr *out)
{
    if (!y || !uv || !out || !out->y || !out->cb || !out->cr ||
        !width || !height || ((width | height) & 1) ||
        (is_422 != 0 && is_422 != 1) ||
        (out->chroma_step != 1 && out->chroma_step != 2))
        return 0;
    const unsigned rows = height / 2;
    const unsigned src_rows = is_422 ? height : rows;
    const size_t chroma_bytes = (width / 2) * out->chroma_step;
    if (y_stride < width || uv_stride < width || y_size < width || uv_size < width ||
        height - 1 > (y_size - width) / y_stride ||
        src_rows - 1 > (uv_size - width) / uv_stride ||
        out->ystride < width || out->cstride < chroma_bytes ||
        height - 1 > (SIZE_MAX - width) / out->ystride ||
        rows - 1 > (SIZE_MAX - chroma_bytes) / out->cstride)
        return 0;

    for (unsigned row = 0; row < height; ++row)
        memcpy((uint8_t *)out->y + row * out->ystride, y + row * y_stride, width);
    for (unsigned row = 0; row < rows; ++row) {
        const uint8_t *src = uv + row * (is_422 ? 2 : 1) * uv_stride;
        uint8_t *cb = (uint8_t *)out->cb + row * out->cstride;
        uint8_t *cr = (uint8_t *)out->cr + row * out->cstride;
        if (!is_422 && out->chroma_step == 2 && cr == cb + 1) {
            memcpy(cb, src, width);
            continue;
        }
        for (unsigned x = 0; x < width; x += 2) {
            size_t index = x / 2 * out->chroma_step;
            cb[index] = is_422 ? (src[x] + src[uv_stride + x] + 1) / 2 : src[x];
            cr[index] = is_422 ? (src[x + 1] + src[uv_stride + x + 1] + 1) / 2 : src[x + 1];
        }
    }
    return 1;
}
