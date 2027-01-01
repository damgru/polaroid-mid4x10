// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <aidl/android/hardware/common/NativeHandle.h>
#include <cros_gralloc/cros_gralloc_handle.h>
#include <hardware/gralloc.h>
#include <drm/drm_fourcc.h>
#include <android-base/unique_fd.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <utility>
#include "MidCameraCapture.h"

// Private ARM probe. Only accept this minigbm build's two-plane NV12 layout.
// Registration retains the handle address. Binder's descriptors expire at
// transaction return, so keep our own copies until after unregistration.
class MidCameraOutput {
    cros_gralloc_handle h{};
    android::base::unique_fd fds[2];
    const gralloc_module_t* hal = nullptr;

public:
    MidCameraOutput() = default;
    MidCameraOutput(const MidCameraOutput&) = delete;
    MidCameraOutput& operator=(const MidCameraOutput&) = delete;
    MidCameraOutput(MidCameraOutput&&) = delete;
    MidCameraOutput& operator=(MidCameraOutput&&) = delete;
    ~MidCameraOutput() {
        if (hal) hal->unregisterBuffer(hal, &h);
    }

    bool importBuffer(const aidl::android::hardware::common::NativeHandle& buffer) {
        if (hal) return false;
        constexpr size_t words = (sizeof(cros_gralloc_handle) - sizeof(native_handle_t)) / sizeof(int);
        if (buffer.fds.size() != 2 || buffer.ints.size() != words - 2) return false;
        android::base::unique_fd copies[2];
        h.version = sizeof(native_handle_t);
        h.numFds = 2;
        h.numInts = words - 2;
        for (int i = 0; i < 2; ++i) {
            copies[i].reset(fcntl(buffer.fds[i].get(), F_DUPFD_CLOEXEC, 0));
            if (!copies[i].ok()) return false;
            h.fds[i] = copies[i].get();
        }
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
        auto gralloc = reinterpret_cast<const gralloc_module_t*>(module);
        if (!gralloc->lock_ycbcr || !gralloc->unlock || !gralloc->registerBuffer ||
            !gralloc->unregisterBuffer || gralloc->registerBuffer(gralloc, &h)) return false;
        for (int i = 0; i < 2; ++i) fds[i] = std::move(copies[i]);
        hal = gralloc;
        return true;
    }

    bool write(MidCameraCapture& source, int video, int64_t* timestamp, int cancelFd) {
        android_ycbcr view{};
        if (!hal || !timestamp || hal->lock_ycbcr(hal, &h, GRALLOC_USAGE_SW_WRITE_OFTEN,
                                                  0, 0, 640, 480, &view)) return false;
        bool ok = source.start(video) && source.next(video, &view, timestamp, cancelFd);
        return !hal->unlock(hal, &h) && ok;
    }
};
