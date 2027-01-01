// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { MID_CAMERA_JPEG_CAPACITY = 512 * 1024 };

// Full-range GC0329 VGA, NV12M or NV16M. The caller owns disjoint source
// planes and a writable Android CameraBlob allocation. Returns payload bytes
// excluding the footer, or zero on failure. No partial result may be used.
size_t mid_camera_jpeg(const uint8_t *y, size_t y_size, size_t y_stride,
                       const uint8_t *uv, size_t uv_size, size_t uv_stride,
                       int is_422, int quality, uint8_t *blob, size_t capacity);

#ifdef __cplusplus
}
#endif
