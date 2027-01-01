// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <aidl/android/hardware/common/NativeHandle.h>
#include <cros_gralloc/cros_gralloc_handle.h>
#include <cros_gralloc/cros_gralloc_buffer_metadata.h>
#include <linux/dma-buf.h>
#include <sys/ioctl.h>
#include <cerrno>
#include <cstring>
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
    android::base::unique_fd fds[3];
    const gralloc_module_t* hal = nullptr;

    // Camera2 can attach an allocator metadata region after the two
    // aliased pixel planes. The region may be an exact-sized memfd or
    // a page-rounded DMA-BUF, but never a third alias of the pixels.
    bool validMetadata(const struct stat& pixels) const {
        const uint64_t bytes = h.reserved_region_size;
        if (h.numFds == 2) return bytes == 0;
        constexpr uint64_t limit = 256ULL << 20;
        struct stat meta{};
        const int fd = h.fds[2];
        if (bytes < sizeof(cros_gralloc_buffer_metadata) || h.total_size > limit ||
            bytes >= h.total_size || h.total_size - bytes != uint64_t(pixels.st_size) ||
            fstat(fd, &meta) || meta.st_size < 0 || uint64_t(meta.st_size) < bytes ||
            (meta.st_dev == pixels.st_dev && meta.st_ino == pixels.st_ino)) return false;
        if (S_ISREG(meta.st_mode) && uint64_t(meta.st_size) == bytes && fcntl(fd, F_GET_SEALS) >= 0)
            return true;
        dma_buf_export_sync_file snapshot{};
        snapshot.flags = DMA_BUF_SYNC_READ;
        snapshot.fd = -1;
        int ret;
        do {
            ret = ioctl(fd, DMA_BUF_IOCTL_EXPORT_SYNC_FILE, &snapshot);
        } while (ret < 0 && errno == EINTR);
        if (ret || snapshot.fd < 0) return false;
        close(snapshot.fd);
        return true;
    }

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
        const size_t count = buffer.fds.size();
        if ((count != 2 && count != 3) || buffer.ints.size() != words - count) return false;
        android::base::unique_fd copies[3];
        h.version = sizeof(native_handle_t);
        h.numFds = count;
        h.numInts = words - count;
        for (size_t i = 0; i < count; ++i) {
            copies[i].reset(fcntl(buffer.fds[i].get(), F_DUPFD_CLOEXEC, 0));
            if (!copies[i].ok()) return false;
            h.fds[i] = copies[i].get();
        }
        memcpy(reinterpret_cast<char*>(&h) + sizeof(native_handle_t) + count * sizeof(int),
               buffer.ints.data(), buffer.ints.size() * sizeof(int));
        if (h.width != 640 || h.height != 480 || h.num_planes != 2 || h.tiling ||
            h.magic != cros_gralloc_magic || !h.id || h.usage & GRALLOC_USAGE_PROTECTED ||
            h.use_flags & BO_USE_PROTECTED ||
            h.format != DRM_FORMAT_NV12 || h.format_modifier || h.offsets[0] ||
            h.droid_format != HAL_PIXEL_FORMAT_YCbCr_420_888) return false;
        struct stat stats[2]{};
        for (int i = 0; i < 2; ++i) {
            uint64_t end = h.offsets[i] + uint64_t(h.strides[i]) * (i ? 240 : 480);
            if (h.strides[i] < 640 || fstat(h.fds[i], &stats[i]) || stats[i].st_size <= 0 ||
                end > uint64_t(stats[i].st_size)) return false;
        }
        if (stats[0].st_ino != stats[1].st_ino || stats[0].st_dev != stats[1].st_dev ||
            h.offsets[1] < uint64_t(h.strides[0]) * 480 || !validMetadata(stats[0])) return false;
        const hw_module_t* module = nullptr;
        if (hw_get_module(GRALLOC_HARDWARE_MODULE_ID, &module) || !module) return false;
        auto gralloc = reinterpret_cast<const gralloc_module_t*>(module);
        if (!gralloc->lock_ycbcr || !gralloc->unlock || !gralloc->registerBuffer ||
            !gralloc->unregisterBuffer || gralloc->registerBuffer(gralloc, &h)) return false;
        for (size_t i = 0; i < count; ++i) fds[i] = std::move(copies[i]);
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
