// SPDX-License-Identifier: Apache-2.0
// GC0329 session lifecycle and VGA preview buffer negotiation.
#include "MidCameraMetadata.h"
#include "MidCameraOutput.h"

#include <aidl/android/hardware/camera/common/Status.h>
#include <aidl/android/hardware/camera/device/BnCameraDevice.h>
#include <aidl/android/hardware/camera/device/BnCameraDeviceSession.h>
#include <android-base/unique_fd.h>
#include <fmq/AidlMessageQueue.h>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <map>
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

using aidl::android::hardware::graphics::common::BufferUsage;
using aidl::android::hardware::graphics::common::PixelFormat;
constexpr unsigned kBuffers = MidCameraCapture::count;

bool supportsPreview(const StreamConfiguration& config) {
    if (config.operationMode != StreamConfigurationMode::NORMAL_MODE ||
        config.multiResolutionInputImage || !config.sessionParams.metadata.empty() ||
        config.streams.size() != 1) return false;
    const auto& s = config.streams.front();
    if (s.streamType != StreamType::OUTPUT || s.id < 0 || s.width != 640 || s.height != 480 ||
        s.rotation != StreamRotation::ROTATION_0 || s.bufferSize || s.groupId != -1 ||
        !s.physicalCameraId.empty() || s.colorSpace != -1 ||
        (static_cast<int64_t>(s.usage) & static_cast<int64_t>(BufferUsage::PROTECTED))) return false;
    if (s.format != PixelFormat::IMPLEMENTATION_DEFINED && s.format != PixelFormat::YCBCR_420_888)
        return false;
    for (auto mode : s.sensorPixelModesUsed)
        if (static_cast<int32_t>(mode) != ANDROID_SENSOR_PIXEL_MODE_DEFAULT) return false;
    const auto use = static_cast<int64_t>(s.useCase);
    return static_cast<int64_t>(s.dynamicRangeProfile) ==
                   ANDROID_REQUEST_AVAILABLE_DYNAMIC_RANGE_PROFILES_MAP_STANDARD &&
           (use == ANDROID_SCALER_AVAILABLE_STREAM_USE_CASES_DEFAULT ||
            use == ANDROID_SCALER_AVAILABLE_STREAM_USE_CASES_PREVIEW);
}

// The two CIF planes back the same VGA mode for both Android formats.
bool reservePreview(int fd) {
    v4l2_requestbuffers req{};
    req.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
    req.memory = V4L2_MEMORY_MMAP;
    req.count = kBuffers;
    if (ioctl(fd, VIDIOC_REQBUFS, &req)) return false;
    bool valid = req.count >= kBuffers;
    for (unsigned i = 0; valid && i < kBuffers; ++i) {
        v4l2_plane planes[2]{};
        v4l2_buffer b{};
        b.type = req.type;
        b.memory = req.memory;
        b.index = i;
        b.length = 2;
        b.m.planes = planes;
        valid = !ioctl(fd, VIDIOC_QUERYBUF, &b) && b.length == 2 &&
                planes[0].length >= 640 * 480 && planes[1].length >= 640 * 240;
    }
    if (!valid) {
        req.count = 0;
        ioctl(fd, VIDIOC_REQBUFS, &req);
    }
    return valid;
}

class Session final : public BnCameraDeviceSession {
    std::mutex mutex;
    android::base::unique_fd capture;
    MidCameraCapture source;
    int32_t previewId = -1;
    std::map<int64_t, MidCameraOutput> outputs;
    CameraMetadata lastSettings;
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
        outputs.clear();
        lastSettings.metadata.clear();
        previewId = -1;
        source.stop(capture.get());
        capture.reset();
        requests.reset();
        results.reset();
        callback.reset();
        return ScopedAStatus::ok();
    }

    ScopedAStatus flush() override {
        // Synchronous capture holds the session lock until callbacks are queued.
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

    ScopedAStatus configureStreams(const StreamConfiguration& config,
                                   std::vector<HalStream>* out) override {
        std::lock_guard lock(mutex);
        out->clear();
        if (!capture.ok()) return error(Status::INTERNAL_ERROR);
        if (!supportsPreview(config)) return error(Status::ILLEGAL_ARGUMENT);
        if (previewId < 0 && !reservePreview(capture.get())) return error(Status::INTERNAL_ERROR);
        source.stop(capture.get());
        const auto& stream = config.streams.front();
        if (previewId != stream.id) outputs.clear();
        lastSettings.metadata.clear();
        HalStream hal{};
        hal.id = previewId = stream.id;
        hal.overrideFormat = PixelFormat::YCBCR_420_888;
        hal.overrideDataSpace = stream.dataSpace;
        hal.producerUsage = BufferUsage::CPU_WRITE_OFTEN;
        hal.maxBuffers = 2;  // Android output buffers, independent of the CIF queue.
        out->push_back(hal);
        return ScopedAStatus::ok();
    }
    ScopedAStatus configureStreamsV2(const StreamConfiguration& config,
                                     ConfigureStreamsRet* out) override {
        return configureStreams(config, &out->halStreams);
    }
    // Synchronous prototype for one fence-free gralloc buffer.
    ScopedAStatus processCaptureRequest(const std::vector<CaptureRequest>& batch,
                                       const std::vector<BufferCache>& removed, int32_t* processed) override {
        *processed = 0;
        std::lock_guard lock(mutex);
        if (!capture.ok()) return error(Status::INTERNAL_ERROR);
        // AIDL requires eviction even when the accompanying request fails.
        for (const auto& entry : removed)
            if (entry.streamId == previewId) outputs.erase(entry.bufferId);
        if (previewId < 0 || batch.size() != 1)
            return error(Status::ILLEGAL_ARGUMENT);
        const auto& req = batch.front();
        if (req.inputBuffer.streamId != -1 || req.outputBuffers.size() != 1 ||
            !req.physicalCameraSettings.empty()) return error(Status::ILLEGAL_ARGUMENT);
        const auto& dst = req.outputBuffers.front();
        if (dst.streamId != previewId || dst.bufferId <= 0 || dst.status != BufferStatus::OK ||
            !dst.acquireFence.fds.empty() || !dst.acquireFence.ints.empty() ||
            !dst.releaseFence.fds.empty() || !dst.releaseFence.ints.empty())
            return error(Status::ILLEGAL_ARGUMENT);
        const bool fresh = !dst.buffer.fds.empty() || !dst.buffer.ints.empty();
        auto output = outputs.find(dst.bufferId);
        if (fresh != (output == outputs.end())) return error(Status::ILLEGAL_ARGUMENT);
        CameraMetadata queued;
        if (req.fmqSettingsSize) {
            if (req.fmqSettingsSize < 0 || req.fmqSettingsSize > requests->availableToRead() ||
                !req.settings.metadata.empty()) return error(Status::ILLEGAL_ARGUMENT);
            queued.metadata.resize(req.fmqSettingsSize);
            if (!requests->read(reinterpret_cast<int8_t*>(queued.metadata.data()), queued.metadata.size()))
                return error(Status::ILLEGAL_ARGUMENT);
        }
        const auto& supplied = req.fmqSettingsSize ? queued.metadata : req.settings.metadata;
        const auto& bytes = supplied.empty() ? lastSettings.metadata : supplied;
        int still, quality;
        if (!mid_camera_settings(reinterpret_cast<const camera_metadata_t*>(bytes.data()),
                                 bytes.size(), &still, &quality) || still)
            return error(Status::ILLEGAL_ARGUMENT);
        if (fresh) {
            output = outputs.try_emplace(dst.bufferId).first;
            if (!output->second.importBuffer(dst.buffer)) {
                outputs.erase(output);
                return error(Status::ILLEGAL_ARGUMENT);
            }
        }
        int64_t timestamp = 0;
        if (!output->second.write(source, capture.get(), &timestamp)) {
            if (fresh) outputs.erase(output);
            return error(Status::INTERNAL_ERROR);
        }

        std::vector<CaptureResult> resultsBatch(1);
        auto& result = resultsBatch.front();
        auto metadata = allocate_camera_metadata(1, 8);
        if (!metadata || add_camera_metadata_entry(metadata, ANDROID_SENSOR_TIMESTAMP, &timestamp, 1)) {
            if (metadata) free_camera_metadata(metadata);
            return error(Status::INTERNAL_ERROR);
        }
        auto status = packet(metadata, &result.result);
        if (!status.isOk()) return status;
        result.frameNumber = req.frameNumber;
        result.partialResult = 1;
        result.inputBuffer.streamId = -1;
        auto& returned = result.outputBuffers.emplace_back();
        returned.streamId = previewId;
        returned.bufferId = dst.bufferId;
        returned.status = BufferStatus::OK;
        ShutterMsg shutter{};
        shutter.frameNumber = req.frameNumber;
        shutter.timestamp = timestamp;
        shutter.readoutTimestamp = timestamp;
        std::vector<NotifyMsg> events;
        events.push_back(NotifyMsg::make<NotifyMsg::shutter>(std::move(shutter)));
        if (!callback->notify(events).isOk()) return error(Status::INTERNAL_ERROR);
        // Keep the inline packet intact if the consumer has not drained the FMQ.
        auto& payload = result.result.metadata;
        if (results->availableToWrite() >= payload.size() &&
            results->write(reinterpret_cast<const int8_t*>(payload.data()), payload.size())) {
            result.fmqResultSize = payload.size();
            payload.clear();
        }
        if (!callback->processCaptureResult(resultsBatch).isOk()) return error(Status::INTERNAL_ERROR);
        if (!supplied.empty()) lastSettings.metadata = supplied;
        *processed = 1;
        return ScopedAStatus::ok();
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

    ScopedAStatus isStreamCombinationSupported(const device::StreamConfiguration& config, bool* out) override {
        if (!out) return error(Status::ILLEGAL_ARGUMENT);
        *out = supportsPreview(config);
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
            pix.pixelformat != V4L2_PIX_FMT_NV12M || pix.num_planes != 2 ||
            pix.plane_fmt[0].bytesperline != 640 || pix.plane_fmt[1].bytesperline != 640)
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
