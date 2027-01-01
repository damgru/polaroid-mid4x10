// SPDX-License-Identifier: Apache-2.0
// GC0329 session lifecycle. Stream configuration is not yet available.
#include "MidCameraMetadata.h"

#include <aidl/android/hardware/camera/common/Status.h>
#include <aidl/android/hardware/camera/device/BnCameraDevice.h>
#include <aidl/android/hardware/camera/device/BnCameraDeviceSession.h>
#include <android-base/unique_fd.h>
#include <fmq/AidlMessageQueue.h>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <memory>
#include <mutex>
#include <sys/ioctl.h>
#include <sys/mman.h>

namespace {
namespace device = aidl::android::hardware::camera::device;
using aidl::android::hardware::camera::common::CameraResourceCost;
using aidl::android::hardware::camera::common::Status;
using ndk::ScopedAStatus;

ScopedAStatus error(Status status) {
    return ScopedAStatus::fromServiceSpecificError(static_cast<int32_t>(status));
}

ScopedAStatus packet(camera_metadata_t* source, device::CameraMetadata* out) {
    std::unique_ptr<camera_metadata_t, decltype(&free_camera_metadata)> owner(
            source, free_camera_metadata);
    if (!out) return error(Status::ILLEGAL_ARGUMENT);
    auto& data = out->metadata;
    data.clear();
    if (!source) return error(Status::INTERNAL_ERROR);
    const size_t size = get_camera_metadata_compact_size(source);
    data.resize(size);
    const auto* copy = copy_camera_metadata(data.data(), size, source);
    if (!copy || validate_camera_metadata_structure(copy, &size)) {
        data.clear();
        return error(Status::INTERNAL_ERROR);
    }
    return ScopedAStatus::ok();
}

using namespace device;
using aidl::android::hardware::common::fmq::SynchronizedReadWrite;
using Descriptor = aidl::android::hardware::common::fmq::MQDescriptor<int8_t, SynchronizedReadWrite>;
using Queue = android::AidlMessageQueue<int8_t, SynchronizedReadWrite>;

// The diskless guest has no property service for ashmem selection. Match
// libfmq's read pointer, write pointer and byte ring with sealed memfds.
std::unique_ptr<Queue> makeQueue() {
    constexpr int bytes = 16 * 1024;
    Descriptor desc;
    desc.quantum = 1;
    desc.flags = android::hardware::kSynchronizedReadWrite;
    desc.grantors = {{0, 0, 8}, {0, 8, 8}, {0, 16, bytes}};
    desc.handle.fds.emplace_back(memfd_create("camera-fmq", MFD_CLOEXEC | MFD_ALLOW_SEALING));
    int fd = desc.handle.fds[0].get();
    if (fd < 0 || ftruncate(fd, 16 + bytes) ||
        fcntl(fd, F_ADD_SEALS, F_SEAL_GROW | F_SEAL_SHRINK)) return nullptr;
    auto q = std::make_unique<Queue>(desc);
    if (!q->isValid()) return nullptr;
    return q;
}

ScopedAStatus settings(RequestTemplate type, CameraMetadata* out) {
    if (type != RequestTemplate::PREVIEW && type != RequestTemplate::STILL_CAPTURE) {
        if (out) out->metadata.clear();
        return error(Status::ILLEGAL_ARGUMENT);
    }
    return packet(mid_camera_request(type == RequestTemplate::STILL_CAPTURE), out);
}

class Session final : public BnCameraDeviceSession {
    std::mutex mutex;
    android::base::unique_fd capture;
    std::shared_ptr<ICameraDeviceCallback> callback;
    std::unique_ptr<Queue> requests = makeQueue(), results = makeQueue();

    ScopedAStatus reject() {
        std::lock_guard lock(mutex);
        return error(capture.ok() ? Status::ILLEGAL_ARGUMENT : Status::INTERNAL_ERROR);
    }

public:
    Session(android::base::unique_fd fd, std::shared_ptr<ICameraDeviceCallback> cb)
        : capture(std::move(fd)), callback(std::move(cb)) {}

    bool active() {
        std::lock_guard lock(mutex);
        return capture.ok() && requests && results;
    }

    ScopedAStatus close() override {
        std::lock_guard lock(mutex);
        capture.reset();
        requests.reset();
        results.reset();
        callback.reset();
        return ScopedAStatus::ok();
    }

    ScopedAStatus flush() override {
        // Until configureStreams succeeds there can be no pending buffers.
        return active() ? ScopedAStatus::ok() : error(Status::INTERNAL_ERROR);
    }

    ScopedAStatus constructDefaultRequestSettings(RequestTemplate type, CameraMetadata* out) override {
        return active() ? settings(type, out) : error(Status::INTERNAL_ERROR);
    }

    ScopedAStatus getCaptureRequestMetadataQueue(Descriptor* out) override {
        std::lock_guard lock(mutex);
        if (!requests) return error(Status::INTERNAL_ERROR);
        *out = requests->dupeDesc();
        return ScopedAStatus::ok();
    }

    ScopedAStatus getCaptureResultMetadataQueue(Descriptor* out) override {
        std::lock_guard lock(mutex);
        if (!results) return error(Status::INTERNAL_ERROR);
        *out = results->dupeDesc();
        return ScopedAStatus::ok();
    }

    ScopedAStatus isReconfigurationRequired(const CameraMetadata& oldParams,
                                            const CameraMetadata& newParams, bool* out) override {
        if (!active()) return error(Status::INTERNAL_ERROR);
        *out = oldParams.metadata != newParams.metadata;
        return ScopedAStatus::ok();
    }

    ScopedAStatus configureStreams(const StreamConfiguration&, std::vector<HalStream>*) override {
        return reject();
    }
    ScopedAStatus configureStreamsV2(const StreamConfiguration&, ConfigureStreamsRet*) override {
        return reject();
    }
    ScopedAStatus processCaptureRequest(const std::vector<CaptureRequest>&,
                                       const std::vector<BufferCache>&, int32_t* processed) override {
        *processed = 0;
        return reject();
    }
    ScopedAStatus signalStreamFlush(const std::vector<int32_t>&, int32_t) override {
        return flush();
    }
    ScopedAStatus repeatingRequestEnd(int32_t, const std::vector<int32_t>&) override {
        return flush();
    }
    ScopedAStatus switchToOffline(const std::vector<int32_t>&, CameraOfflineSessionInfo*,
                                 std::shared_ptr<ICameraOfflineSession>*) override {
        return reject();
    }
};

class MidCameraDevice final : public device::BnCameraDevice {
    std::mutex mutex;
    std::weak_ptr<Session> current;
    const std::string path;
public:
    explicit MidCameraDevice(const char* node) : path(node) {}

    ScopedAStatus getCameraCharacteristics(device::CameraMetadata* out) override {
        return packet(mid_camera_characteristics(), out);
    }

    ScopedAStatus getPhysicalCameraCharacteristics(const std::string&,
                                                  device::CameraMetadata* out) override {
        // This is a standalone camera, not a physical member of a logical group.
        if (out) out->metadata.clear();
        return error(Status::ILLEGAL_ARGUMENT);
    }

    ScopedAStatus getResourceCost(CameraResourceCost* out) override {
        if (!out) return error(Status::ILLEGAL_ARGUMENT);
        out->resourceCost = 100;
        out->conflictingDevices.clear();
        return ScopedAStatus::ok();
    }

    ScopedAStatus constructDefaultRequestSettings(device::RequestTemplate type,
                                                  device::CameraMetadata* out) override {
        return settings(type, out);
    }

    ScopedAStatus isStreamCombinationSupported(const device::StreamConfiguration&, bool* out) override {
        if (!out) return error(Status::ILLEGAL_ARGUMENT);
        *out = false;
        return ScopedAStatus::ok();
    }

    ScopedAStatus isStreamCombinationWithSettingsSupported(
            const device::StreamConfiguration& config, bool* out) override {
        return isStreamCombinationSupported(config, out);
    }

    ScopedAStatus getSessionCharacteristics(const device::StreamConfiguration&,
                                           device::CameraMetadata* out) override {
        if (out) out->metadata.clear();
        return error(Status::ILLEGAL_ARGUMENT);
    }

    ScopedAStatus open(const std::shared_ptr<device::ICameraDeviceCallback>& callback,
                       std::shared_ptr<device::ICameraDeviceSession>* out) override {
        if (!out) return error(Status::ILLEGAL_ARGUMENT);
        out->reset();
        if (!callback) return error(Status::ILLEGAL_ARGUMENT);
        std::lock_guard lock(mutex);
        if (auto existing = current.lock(); existing && existing->active())
            return error(Status::CAMERA_IN_USE);
        android::base::unique_fd fd(::open(path.c_str(), O_RDWR | O_NONBLOCK | O_CLOEXEC));
        if (!fd.ok()) return error(Status::CAMERA_DISCONNECTED);
        v4l2_format fmt{};
        fmt.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
        auto& pix = fmt.fmt.pix_mp;
        pix.width = 640;
        pix.height = 480;
        pix.pixelformat = V4L2_PIX_FMT_NV12M;
        pix.field = V4L2_FIELD_NONE;
        if (ioctl(fd.get(), VIDIOC_S_FMT, &fmt) || pix.width != 640 || pix.height != 480 ||
            pix.pixelformat != V4L2_PIX_FMT_NV12M || pix.num_planes != 2)
            return error(Status::INTERNAL_ERROR);
        auto session = ndk::SharedRefBase::make<Session>(std::move(fd), callback);
        if (!session->active()) return error(Status::INTERNAL_ERROR);
        current = session;
        *out = session;
        return ScopedAStatus::ok();
    }

    ScopedAStatus openInjectionSession(const std::shared_ptr<device::ICameraDeviceCallback>& callback,
                                      std::shared_ptr<device::ICameraInjectionSession>* out) override {
        if (!out) return error(Status::ILLEGAL_ARGUMENT);
        out->reset();
        return error(callback ? Status::OPERATION_NOT_SUPPORTED : Status::ILLEGAL_ARGUMENT);
    }

    ScopedAStatus setTorchMode(bool) override {
        return error(Status::OPERATION_NOT_SUPPORTED);
    }

    ScopedAStatus turnOnTorchWithStrengthLevel(int32_t strength) override {
        return error(strength < 1 ? Status::ILLEGAL_ARGUMENT : Status::OPERATION_NOT_SUPPORTED);
    }

    ScopedAStatus getTorchStrengthLevel(int32_t* out) override {
        if (!out) return error(Status::ILLEGAL_ARGUMENT);
        *out = 0;
        return error(Status::OPERATION_NOT_SUPPORTED);
    }

    ScopedAStatus warmUp() override { return ScopedAStatus::ok(); }
};
}  // namespace

std::shared_ptr<aidl::android::hardware::camera::device::ICameraDevice> mid_camera_device(const char* path) {
    return ndk::SharedRefBase::make<MidCameraDevice>(path);
}
