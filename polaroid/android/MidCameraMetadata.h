// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <system/camera_metadata.h>
#include "MidCameraJpeg.h"

#ifdef __cplusplus
extern "C" {
#endif

// Prototype GC0329 profile. The caller frees returned Android packets with
// free_camera_metadata(). No physical stream or HAL capability is registered.
camera_metadata_t *mid_camera_characteristics(void);
camera_metadata_t *mid_camera_request(int still);
int mid_camera_settings(const camera_metadata_t *m, size_t bytes, int *still, int *quality);
camera_metadata_t *mid_camera_result(int64_t timestamp_ns, int quality, size_t jpeg_bytes);

#ifdef __cplusplus
}
#endif
