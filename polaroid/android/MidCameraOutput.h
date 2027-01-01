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
#include <memory>
#include <new>
#include <utility>
#include "MidCameraCapture.h"
#include "MidCameraJpeg.h"
#include "MidCameraMetadata.h"

// Private ARM probe. Only accept this minigbm build's NV12 and JPEG BLOB layouts.
// Registration retains the handle address. Binder's descriptors expire at
// transaction return, so keep our own copies until after unregistration.
class MidCameraOutput {
    cros_gralloc_handle h{};
    android::base::unique_fd fds[3];
    const gralloc_module_t* hal = nullptr;

    static bool isDmaBuf(int fd) {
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

    // AIDL minigbm appends a separate metadata fd after the pixel planes.
    // Accept an exact-sized memfd or a page-rounded DMA-BUF.
    bool validMetadata(const struct stat& pixels) const {
        const uint64_t bytes = h.reserved_region_size;
        if (unsigned(h.numFds) == h.num_planes) return bytes == 0;
        constexpr uint64_t limit = 256ULL << 20;
        struct stat meta{};
        const int fd = h.fds[h.num_planes];
        if (bytes < sizeof(cros_gralloc_buffer_metadata) || h.total_size > limit ||
            bytes >= h.total_size || h.total_size - bytes != uint64_t(pixels.st_size) ||
            fstat(fd, &meta) || meta.st_size < 0 || uint64_t(meta.st_size) < bytes ||
            (meta.st_dev == pixels.st_dev && meta.st_ino == pixels.st_ino)) return false;
        return (S_ISREG(meta.st_mode) && uint64_t(meta.st_size) == bytes && fcntl(fd, F_GET_SEALS) >= 0)
               || isDmaBuf(fd);
    }

    bool validBlob(size_t capacity) const {
        struct stat pixels{};
        // width is the logical byte capacity. The backing allocation may
        // include padding after the single R8 row, never part of CameraBlob.
        return capacity == MID_CAMERA_JPEG_CAPACITY && h.width == capacity && h.height == 1 &&
               h.format == DRM_FORMAT_R8 && h.droid_format == HAL_PIXEL_FORMAT_BLOB &&
               h.strides[0] >= capacity && h.pixel_stride == h.strides[0] &&
               h.sizes[0] == h.strides[0] && h.total_size <= (256ULL << 20) &&
               h.total_size >= h.reserved_region_size &&
               h.total_size - h.reserved_region_size >= h.sizes[0] &&
               !fstat(h.fds[0], &pixels) && pixels.st_size > 0 &&
               uint64_t(pixels.st_size) == h.total_size - h.reserved_region_size &&
               isDmaBuf(h.fds[0]) && validMetadata(pixels);
    }

    bool validPreview() const {
        if (h.width != 640 || h.height != 480 || h.format != DRM_FORMAT_NV12 ||
            h.droid_format != HAL_PIXEL_FORMAT_YCbCr_420_888) return false;
        struct stat stats[2]{};
        for (int i = 0; i < 2; ++i) {
            uint64_t end = h.offsets[i] + uint64_t(h.strides[i]) * (i ? 240 : 480);
            if (h.strides[i] < 640 || fstat(h.fds[i], &stats[i]) || stats[i].st_size <= 0 ||
                end > uint64_t(stats[i].st_size)) return false;
        }
        return stats[0].st_ino == stats[1].st_ino && stats[0].st_dev == stats[1].st_dev &&
               h.offsets[1] >= uint64_t(h.strides[0]) * 480 && validMetadata(stats[0]);
    }

    bool writeBlob(MidCameraCapture& source, int video, int64_t* timestamp, int cancelFd,
                   int quality, size_t* jpegSize, MidCameraOutput* preview) {
        if (!jpegSize || quality < 1 || quality > 100) return false;
        if (preview) {
            // Reject aliases even when Binder delivered distinct descriptors.
            struct stat jpeg{}, nv12{};
            if (!preview->hal || preview->h.droid_format != HAL_PIXEL_FORMAT_YCbCr_420_888 ||
                fstat(h.fds[0], &jpeg) || fstat(preview->h.fds[0], &nv12) ||
                (jpeg.st_dev == nv12.st_dev && jpeg.st_ino == nv12.st_ino)) return false;
        }
        constexpr size_t yBytes = 640 * 480, uvBytes = yBytes / 2;
        // Dequeue and requeue before encoding, without holding the output lock.
        std::unique_ptr<uint8_t[]> frame(new (std::nothrow) uint8_t[yBytes + uvBytes]);
        if (!frame) return false;
        auto uv = frame.get() + yBytes;
        android_ycbcr view{};
        view.y = frame.get();
        view.cb = uv;
        view.cr = uv + 1;
        view.ystride = view.cstride = 640;
        view.chroma_step = 2;
        int64_t when = 0;
        if (!source.start(video) || !source.next(video, &view, &when, cancelFd)) return false;
        // Reuse the JPEG input for the paired output. Never read a write-only
        // gralloc mapping or hold one output lock while taking the other.
        if (preview) {
            android_ycbcr dst{};
            auto module = preview->hal;
            auto handle = &preview->h;
            if (module->lock_ycbcr(module, handle, GRALLOC_USAGE_SW_WRITE_OFTEN,
                                   0, 0, 640, 480, &dst)) return false;
            bool copied = dst.chroma_step == 2 && dst.cb &&
                          dst.cr == static_cast<uint8_t*>(dst.cb) + 1 &&
                          dst.ystride == handle->strides[0] && dst.cstride == handle->strides[1] &&
                          mid_camera_yuv(frame.get(), yBytes, 640, uv, uvBytes, 640, 640, 480, 0, &dst);
            if (module->unlock(module, handle) || !copied) return false;
        }
        void* blob = nullptr;
        int status = hal->lock(hal, &h, GRALLOC_USAGE_SW_WRITE_OFTEN, 0, 0, h.width, 1, &blob);
        if (status) {
            ALOGE("JPEG lock failed (code=%d)", status);
            return false;
        }
        size_t written = mid_camera_jpeg(frame.get(), yBytes, 640, uv, uvBytes, 640, 0,
                                         quality, static_cast<uint8_t*>(blob), h.width);
        status = hal->unlock(hal, &h);
        if (status || !written) {
            ALOGE("JPEG write failed (encoded=%d unlock=%d)", written != 0, status);
            return false;
        }
        *timestamp = when;
        *jpegSize = written;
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

    bool importBuffer(const aidl::android::hardware::common::NativeHandle& buffer,
                      size_t jpegCapacity = 0) {
        if (hal) return false;
        constexpr size_t words = (sizeof(cros_gralloc_handle) - sizeof(native_handle_t)) / sizeof(int);
        const size_t count = buffer.fds.size();
        const size_t planes = jpegCapacity ? 1 : 2;
        if ((count != planes && count != planes + 1) || buffer.ints.size() != words - count) return false;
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
        if (h.num_planes != planes || h.tiling || h.format_modifier || h.offsets[0] ||
            h.magic != cros_gralloc_magic || !h.id || h.usage & GRALLOC_USAGE_PROTECTED ||
            h.use_flags & BO_USE_PROTECTED) return false;
        if (jpegCapacity ? !validBlob(jpegCapacity) : !validPreview()) return false;
        const hw_module_t* module = nullptr;
        if (hw_get_module(GRALLOC_HARDWARE_MODULE_ID, &module) || !module) return false;
        auto gralloc = reinterpret_cast<const gralloc_module_t*>(module);
        if ((jpegCapacity ? !gralloc->lock : !gralloc->lock_ycbcr) ||
            !gralloc->unlock || !gralloc->registerBuffer ||
            !gralloc->unregisterBuffer || gralloc->registerBuffer(gralloc, &h)) return false;
        for (size_t i = 0; i < count; ++i) fds[i] = std::move(copies[i]);
        hal = gralloc;
        return true;
    }

    bool write(MidCameraCapture& source, int video, int64_t* timestamp, int cancelFd,
               int quality = 0, size_t* jpegSize = nullptr, MidCameraOutput* preview = nullptr) {
        if (jpegSize) *jpegSize = 0;
        if (!hal || !timestamp) return false;
        if (h.droid_format == HAL_PIXEL_FORMAT_BLOB)
            return writeBlob(source, video, timestamp, cancelFd, quality, jpegSize, preview);
        if (preview) return false;
        android_ycbcr view{};
        if (hal->lock_ycbcr(hal, &h, GRALLOC_USAGE_SW_WRITE_OFTEN, 0, 0, 640, 480, &view))
            return false;
        bool ok = source.start(video) && source.next(video, &view, timestamp, cancelFd);
        return !hal->unlock(hal, &h) && ok;
    }
};
