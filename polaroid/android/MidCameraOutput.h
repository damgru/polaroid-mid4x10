// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <aidl/android/hardware/common/NativeHandle.h>
#include <cros_gralloc/cros_gralloc_handle.h>
#include <hardware/gralloc.h>
#include <drm/drm_fourcc.h>
#include <sys/stat.h>
#include "MidCameraCapture.h"

// Private ARM probe. Import only the two-plane NV12 layout produced by
// this build of minigbm. Binder owns the fds for the duration of the call.
inline bool mid_camera_output(MidCameraCapture& source, int video,
                              const aidl::android::hardware::common::NativeHandle& buffer,
                              int64_t* timestamp) {
    constexpr size_t words = (sizeof(cros_gralloc_handle) - sizeof(native_handle_t)) / sizeof(int);
    if (buffer.fds.size() != 2 || buffer.ints.size() != words - 2) return false;
    cros_gralloc_handle h{};
    h.version = sizeof(native_handle_t);
    h.numFds = 2;
    h.numInts = words - 2;
    for (int i = 0; i < 2; ++i) h.fds[i] = buffer.fds[i].get();
    memcpy(reinterpret_cast<char*>(&h) + sizeof(native_handle_t) + 2 * sizeof(int),
           buffer.ints.data(), buffer.ints.size() * sizeof(int));
    if (h.width != 640 || h.height != 480 || h.num_planes != 2 || h.reserved_region_size ||
        h.format != DRM_FORMAT_NV12 || h.format_modifier || h.offsets[0] ||
        h.droid_format != HAL_PIXEL_FORMAT_YCbCr_420_888) return false;
    struct stat stats[2]{};
    for (int i = 0; i < 2; ++i) {
        uint64_t end = h.offsets[i] + uint64_t(h.strides[i]) * (i ? 240 : 480);
        if (h.strides[i] < 640 || fstat(h.fds[i], &stats[i]) || stats[i].st_size <= 0 ||
            end > uint64_t(stats[i].st_size)) return false;
    }
    if (stats[0].st_ino != stats[1].st_ino || stats[0].st_dev != stats[1].st_dev ||
        h.offsets[1] < uint64_t(h.strides[0]) * 480) return false;
    const hw_module_t* module = nullptr;
    if (hw_get_module(GRALLOC_HARDWARE_MODULE_ID, &module) || !module) return false;
    auto hal = reinterpret_cast<const gralloc_module_t*>(module);
    if (!hal->lock_ycbcr || hal->registerBuffer(hal, &h)) return false;
    android_ycbcr view{};
    bool ok = false;
    if (!hal->lock_ycbcr(hal, &h, GRALLOC_USAGE_SW_WRITE_OFTEN, 0, 0, 640, 480, &view)) {
        ok = source.start(video) && source.next(video, &view, timestamp);
        if (hal->unlock(hal, &h)) ok = false;
    }
    return !hal->unregisterBuffer(hal, &h) && ok;
}
