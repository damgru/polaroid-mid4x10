// SPDX-License-Identifier: Apache-2.0
// GC0329 session lifecycle and VGA preview and JPEG buffer negotiation.
#define LOG_TAG "MidCameraHAL"
#include "MidCameraMetadata.h"
#include "MidCameraOutput.h"

#include <aidl/android/hardware/camera/common/Status.h>
#include <aidl/android/hardware/camera/device/BnCameraDevice.h>
#include <aidl/android/hardware/camera/device/BnCameraDeviceSession.h>
#include <android-base/unique_fd.h>
#include <fmq/AidlMessageQueue.h>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <linux/sync_file.h>
#include <poll.h>
#include <chrono>
#include <map>
#include <condition_variable>
#include <deque>
#include <thread>
#include <sys/eventfd.h>
#include <log/log.h>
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
using aidl::android::hardware::graphics::common::Dataspace;
constexpr unsigned kBuffers = MidCameraCapture::count;

enum class StreamCheck { Query, Configure, Teardown };

bool supportsOutput(const Stream& s, StreamCheck check);

bool supportsStream(const StreamConfiguration& config, StreamCheck check) {
    // Camera3 serializes even an empty session parameter set.
    const auto& params = config.sessionParams.metadata;
    if (!params.empty()) {
        const size_t bytes = params.size();
        const auto* packet = reinterpret_cast<const camera_metadata_t*>(params.data());
        if (bytes < calculate_camera_metadata_size(0, 0) ||
            validate_camera_metadata_structure(packet, &bytes) || get_camera_metadata_size(packet) != bytes ||
            get_camera_metadata_entry_count(packet)) return false;
    }
    if (config.operationMode != StreamConfigurationMode::NORMAL_MODE ||
        config.multiResolutionInputImage ||
        config.streams.empty() || config.streams.size() > 2) return false;
    const auto& first = config.streams.front();
    if (!supportsOutput(first, check)) return false;
    if (config.streams.size() == 1) return true;
    const auto& second = config.streams.back();
    // Exactly one non-stalling output and one JPEG. The framework may
    // use -1 for both IDs until it actually configures the streams.
    return check != StreamCheck::Teardown && supportsOutput(second, check) &&
           (first.format == PixelFormat::BLOB) != (second.format == PixelFormat::BLOB) &&
           (first.id != second.id || first.id == -1);
}

bool supportsOutput(const Stream& s, StreamCheck check) {
    // Android 17 SessionConfigurationUtils queries outputs before assigning
    // IDs and before calculating the JPEG allocation. Never configure these.
    const bool unassigned = check == StreamCheck::Query && s.id == -1 && s.bufferSize == 0;
    if (s.streamType != StreamType::OUTPUT || (s.id < 0 && !unassigned) ||
        s.rotation != StreamRotation::ROTATION_0 || s.groupId != -1 ||
        !s.physicalCameraId.empty() || s.colorSpace != -1 ||
        (static_cast<int64_t>(s.usage) & static_cast<int64_t>(BufferUsage::PROTECTED))) return false;
    // Camera3FakeStream substitutes for the last removed output. It is
    // never a capturable resolution or a public stream combination.
    if (check == StreamCheck::Teardown) {
        return s.width == 320 && s.height == 240 && !s.bufferSize &&
               s.format == PixelFormat::IMPLEMENTATION_DEFINED && s.dataSpace == Dataspace::UNKNOWN &&
               static_cast<int64_t>(s.usage) == GRALLOC_USAGE_HW_COMPOSER &&
               static_cast<int64_t>(s.useCase) == ANDROID_SCALER_AVAILABLE_STREAM_USE_CASES_DEFAULT &&
               static_cast<int64_t>(s.dynamicRangeProfile) ==
                   ANDROID_REQUEST_AVAILABLE_DYNAMIC_RANGE_PROFILES_MAP_STANDARD;
    }
    if (s.width != 640 || s.height != 480) return false;
    const bool jpeg = s.format == PixelFormat::BLOB;
    if (jpeg) {
        if (s.dataSpace != Dataspace::JFIF || (!unassigned && s.bufferSize != MID_CAMERA_JPEG_CAPACITY))
            return false;
    } else if (s.bufferSize || (s.format != PixelFormat::IMPLEMENTATION_DEFINED &&
                                s.format != PixelFormat::YCBCR_420_888)) {
        return false;
    }
    for (auto mode : s.sensorPixelModesUsed)
        if (static_cast<int32_t>(mode) != ANDROID_SENSOR_PIXEL_MODE_DEFAULT) return false;
    const auto use = static_cast<int64_t>(s.useCase);
    return static_cast<int64_t>(s.dynamicRangeProfile) ==
                   ANDROID_REQUEST_AVAILABLE_DYNAMIC_RANGE_PROFILES_MAP_STANDARD &&
           (use == ANDROID_SCALER_AVAILABLE_STREAM_USE_CASES_DEFAULT ||
            use == (jpeg ? ANDROID_SCALER_AVAILABLE_STREAM_USE_CASES_STILL_CAPTURE
                         : ANDROID_SCALER_AVAILABLE_STREAM_USE_CASES_PREVIEW));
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

// This provider owns a fixed virtual VGA input. Keep only the stopped
// V4L2 queue between sessions. Android buffers and callbacks stay private.
struct IdleQueue {
    std::mutex mutex;
    // The last Binder reference can disappear before ~Session finishes
    // draining the worker. Keep ownership until close returns or drops the fd.
    bool inUse = false;
    android::base::unique_fd fd;
};

class Session final : public BnCameraDeviceSession {
    std::mutex mutex;
    android::base::unique_fd capture;
    MidCameraCapture source;
    const std::shared_ptr<IdleQueue> idle;
    bool reserved;
    std::map<int32_t, size_t> capacities;  // Zero for a preview stream.
    using Key = std::pair<int32_t, int64_t>;
    std::map<Key, std::shared_ptr<MidCameraOutput>> outputs;
    CameraMetadata lastSettings;
    std::shared_ptr<ICameraDeviceCallback> callback;
    std::unique_ptr<Queue> requests = makeQueue(), results = makeQueue();

    ScopedAStatus reject() {
        std::lock_guard lock(mutex);
        return error(capture.ok() ? Status::ILLEGAL_ARGUMENT : Status::INTERNAL_ERROR);
    }

    // Keep an imported buffer alive even when a later Binder call evicts
    // its cache entry. Only the worker touches V4L2 while jobs are pending.
    struct Target {
        Key key;
        std::shared_ptr<MidCameraOutput> output;
        android::base::unique_fd fence;
    };
    struct Job {
        int32_t frame;
        size_t count;
        // Fixed storage keeps keys in the pending queue visible to enqueue()
        // when the worker moves ownership of the handles out of that queue.
        Target targets[2];
        size_t primary = 0;  // JPEG when present, otherwise the sole preview.
        int quality = 0;
        size_t jpegSize = 0;
    };

    // The Binder transaction can end before the producer finishes writing.
    // Keep ownership until a successful wait or transfer back to the client.
    bool waitForProducer(Target& target) {
        if (!target.fence.ok()) return true;
        using namespace std::chrono;
        const auto deadline = steady_clock::now() + seconds(2);
        pollfd fds[] = {{target.fence.get(), POLLIN, 0}, {cancel.get(), POLLIN, 0}};
        for (;;) {
            auto left = ceil<milliseconds>(deadline - steady_clock::now()).count();
            if (left <= 0) return false;
            int ready = poll(fds, 2, static_cast<int>(left));
            if (ready < 0 && errno == EINTR) continue;
            if (ready <= 0 || fds[1].revents || !(fds[0].revents & POLLIN)) return false;
            // A signaled sync_file can also report a producer failure.
            sync_file_info info{};
            if (ioctl(target.fence.get(), SYNC_IOC_FILE_INFO, &info) || info.status <= 0)
                return false;
            target.fence.reset();
            return true;
        }
    }
    static constexpr size_t depth = 2;
    std::deque<Job> pending;
    std::condition_variable changed;
    std::mutex lifecycle;
    bool flushing = false, closing = false, publishing = false;
    android::base::unique_fd cancel{eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC)};
    std::thread worker;

    void deliver(Job& job, int64_t timestamp) {
        std::vector<CaptureResult> batch(1);
        auto& result = batch.front();
        result.frameNumber = job.frame;
        result.inputBuffer.streamId = -1;
        std::vector<NotifyMsg> events;
        if (timestamp > 0 && job.quality) {
            if (!packet(mid_camera_result(timestamp, job.quality, job.jpegSize), &result.result).isOk())
                timestamp = 0;
        } else if (timestamp > 0) {
            auto metadata = allocate_camera_metadata(1, 8);
            if (!metadata || add_camera_metadata_entry(metadata, ANDROID_SENSOR_TIMESTAMP, &timestamp, 1)) {
                if (metadata) free_camera_metadata(metadata);
                timestamp = 0;
            } else if (!packet(metadata, &result.result).isOk()) {
                timestamp = 0;
            }
        }
        if (timestamp <= 0) {
            ErrorMsg failure{};
            failure.frameNumber = job.frame;
            failure.errorStreamId = -1;
            failure.errorCode = ErrorCode::ERROR_REQUEST;
            events.push_back(NotifyMsg::make<NotifyMsg::error>(std::move(failure)));
        } else {
            result.partialResult = 1;
            ShutterMsg shutter{};
            shutter.frameNumber = job.frame;
            shutter.timestamp = timestamp;
            shutter.readoutTimestamp = timestamp;
            events.push_back(NotifyMsg::make<NotifyMsg::shutter>(std::move(shutter)));
        }
        for (size_t i = 0; i < job.count; ++i) {
            auto& target = job.targets[i];
            auto& returned = result.outputBuffers.emplace_back();
            returned.streamId = target.key.first;
            returned.bufferId = target.key.second;
            returned.status = timestamp > 0 ? BufferStatus::OK : BufferStatus::ERROR;
            if (target.fence.ok()) returned.releaseFence.fds.emplace_back(target.fence.release());
        }
        if (!callback->notify(events).isOk()) return;
        auto& payload = result.result.metadata;
        if (!payload.empty() && results->availableToWrite() >= payload.size() &&
            results->write(reinterpret_cast<const int8_t*>(payload.data()), payload.size())) {
            result.fmqResultSize = payload.size();
            payload.clear();
        }
        auto status = callback->processCaptureResult(batch);
        if (!status.isOk()) ALOGE("Camera result callback failed for frame %d", job.frame);
    }

    void run() {
        std::unique_lock lock(mutex);
        for (;;) {
            changed.wait(lock, [&] { return closing || !pending.empty(); });
            if (pending.empty()) return;
            Job job = std::move(pending.front());
            const bool skip = flushing || closing;
            lock.unlock();
            int64_t timestamp = 0;
            bool ready = !skip;
            for (size_t i = 0; ready && i < job.count; ++i)
                ready = waitForProducer(job.targets[i]);
            auto* preview = job.count == 2 ? job.targets[1 - job.primary].output.get() : nullptr;
            if (ready && !job.targets[job.primary].output->write(
                    source, capture.get(), &timestamp, cancel.get(), job.quality, &job.jpegSize, preview))
                timestamp = 0;
            lock.lock();
            if (!timestamp && !skip && !flushing && !closing)
                ALOGE("Frame %d failed at %s (outputs=%zu jpeg=%d)", job.frame,
                      ready ? "capture or output" : "producer fence", job.count, job.quality != 0);
            pending.pop_front();
            publishing = true;
            lock.unlock();
            // The recipient may reuse its buffer as soon as it sees the result.
            deliver(job, timestamp);
            for (auto& target : job.targets) target.output.reset();
            lock.lock();
            publishing = false;
            changed.notify_all();
        }
    }

    void interrupt() {
        if (cancel.ok()) {
            uint64_t one = 1;
            if (TEMP_FAILURE_RETRY(::write(cancel.get(), &one, sizeof(one))) < 0 && errno != EAGAIN)
                ALOGE("Could not interrupt camera capture");
        }
        changed.notify_all();
    }

public:
    Session(android::base::unique_fd fd, std::shared_ptr<ICameraDeviceCallback> cb,
            std::shared_ptr<IdleQueue> queue, bool reused)
        : capture(std::move(fd)), idle(std::move(queue)), reserved(reused), callback(std::move(cb)) {
        if (capture.ok() && requests && results && cancel.ok())
            worker = std::thread(&Session::run, this);
    }

    ~Session() override { close(); }

    bool active() {
        std::lock_guard lock(mutex);
        return capture.ok() && requests && results && cancel.ok();
    }

    ScopedAStatus close() override {
        std::lock_guard lifecycleLock(lifecycle);
        std::unique_lock lock(mutex);
        if (!capture.ok()) return ScopedAStatus::ok();
        closing = true;
        interrupt();
        lock.unlock();
        if (worker.joinable()) worker.join();
        lock.lock();
        outputs.clear();
        lastSettings.metadata.clear();
        capacities.clear();
        source.stop(capture.get());
        cancel.reset();
        requests.reset();
        results.reset();
        callback.reset();
        std::lock_guard queueLock(idle->mutex);
        if (reserved && source.reusable())
            idle->fd = std::move(capture);
        else
            capture.reset();
        idle->inUse = false;
        return ScopedAStatus::ok();
    }

    ScopedAStatus flush() override {
        std::lock_guard lifecycleLock(lifecycle);
        std::unique_lock lock(mutex);
        if (!capture.ok()) return error(Status::INTERNAL_ERROR);
        flushing = true;
        interrupt();
        changed.wait(lock, [&] { return pending.empty() && !publishing; });
        source.stop(capture.get());
        uint64_t count;
        auto n = TEMP_FAILURE_RETRY(::read(cancel.get(), &count, sizeof(count)));
        flushing = false;
        return n == sizeof(count) ? ScopedAStatus::ok() : error(Status::INTERNAL_ERROR);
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
        std::lock_guard lifecycleLock(lifecycle);
        std::unique_lock lock(mutex);
        out->clear();
        changed.wait(lock, [&] { return !publishing; });
        if (!pending.empty()) return error(Status::ILLEGAL_ARGUMENT);
        if (!capture.ok()) return error(Status::INTERNAL_ERROR);
        if (!capacities.empty() && supportsStream(config, StreamCheck::Teardown)) {
            source.stop(capture.get());
            outputs.clear();
            lastSettings.metadata.clear();
            capacities.clear();
            HalStream idle{};
            idle.id = config.streams.front().id;
            idle.overrideFormat = PixelFormat::IMPLEMENTATION_DEFINED;
            idle.overrideDataSpace = Dataspace::UNKNOWN;
            idle.maxBuffers = 1;
            out->push_back(idle);
            return ScopedAStatus::ok();
        }
        if (!supportsStream(config, StreamCheck::Configure)) {
            ALOGE("Unsupported camera configuration (%zu streams, %zu session bytes)",
                  config.streams.size(), config.sessionParams.metadata.size());
            return error(Status::ILLEGAL_ARGUMENT);
        }
        if (!reserved) {
            if (!reservePreview(capture.get())) return error(Status::INTERNAL_ERROR);
            reserved = true;
        }
        source.stop(capture.get());
        std::map<int32_t, size_t> next;
        for (const auto& stream : config.streams) {
            const size_t jpegCapacity = stream.bufferSize;
            next.emplace(stream.id, jpegCapacity);
            HalStream hal{};
            hal.id = stream.id;
            hal.overrideFormat = jpegCapacity ? PixelFormat::BLOB : PixelFormat::YCBCR_420_888;
            hal.overrideDataSpace = stream.dataSpace;
            hal.producerUsage = BufferUsage::CPU_WRITE_OFTEN;
            // ImageReader requests CPU access. Preserve the linear NV12 layout
            // used by the guest mapper for camera output shared with textures.
            if (jpegCapacity)
                hal.producerUsage = static_cast<BufferUsage>(GRALLOC_USAGE_SW_WRITE_OFTEN | GRALLOC_USAGE_HW_CAMERA_WRITE);
            else if ((static_cast<int64_t>(stream.usage) & GRALLOC_USAGE_SW_READ_MASK) == GRALLOC_USAGE_SW_READ_OFTEN)
                hal.producerUsage = static_cast<BufferUsage>(GRALLOC_USAGE_SW_WRITE_OFTEN |
                                                            GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_HW_CAMERA_WRITE);
            hal.maxBuffers = depth;  // Android output buffers, independent of the CIF queue.
            out->push_back(hal);
        }
        for (auto it = outputs.begin(); it != outputs.end();) {
            const auto id = it->first.first;
            if (!next.count(id) || next.at(id) != capacities.at(id))
                it = outputs.erase(it);
            else
                ++it;
        }
        capacities.swap(next);
        lastSettings.metadata.clear();
        return ScopedAStatus::ok();
    }
    ScopedAStatus configureStreamsV2(const StreamConfiguration& config,
                                     ConfigureStreamsRet* out) override {
        return configureStreams(config, &out->halStreams);
    }

    ScopedAStatus processCaptureRequest(const std::vector<CaptureRequest>& batch,
                                       const std::vector<BufferCache>& removed, int32_t* processed) override {
        *processed = 0;
        std::lock_guard lock(mutex);
        if (!capture.ok() || closing) return error(Status::INTERNAL_ERROR);
        // AIDL requires eviction even when the accompanying request fails.
        for (const auto& entry : removed)
            outputs.erase({entry.streamId, entry.bufferId});
        if (capacities.empty() || batch.empty() || batch.size() > depth - pending.size())
            return error(Status::ILLEGAL_ARGUMENT);
        for (const auto& req : batch) {
            auto status = enqueue(req);
            if (!status.isOk()) return status;
            ++*processed;
        }
        return ScopedAStatus::ok();
    }

private:
    ScopedAStatus enqueue(const CaptureRequest& req) {
        if (req.inputBuffer.streamId != -1 || req.outputBuffers.empty() ||
            req.outputBuffers.size() > capacities.size() || !req.physicalCameraSettings.empty())
            return error(Status::ILLEGAL_ARGUMENT);
        Job job{};
        job.frame = req.frameNumber;
        job.count = req.outputBuffers.size();
        bool jpeg = false;
        for (size_t i = 0; i < job.count; ++i) {
            const auto& dst = req.outputBuffers[i];
            auto& target = job.targets[i];
            target.key = {dst.streamId, dst.bufferId};
            auto stream = capacities.find(dst.streamId);
            if (stream == capacities.end() || (i && job.targets[0].key.first == dst.streamId) ||
                dst.bufferId <= 0 || dst.status != BufferStatus::OK ||
                dst.acquireFence.fds.size() > 1 || !dst.acquireFence.ints.empty() ||
                !dst.releaseFence.fds.empty() || !dst.releaseFence.ints.empty())
                return error(Status::ILLEGAL_ARGUMENT);
            for (const auto& other : pending) {
                if (other.frame == job.frame) return error(Status::ILLEGAL_ARGUMENT);
                for (size_t n = 0; n < other.count; ++n)
                    if (other.targets[n].key == target.key) return error(Status::ILLEGAL_ARGUMENT);
            }
            if (stream->second) {
                jpeg = true;
                job.primary = i;
            }
            if (!dst.acquireFence.fds.empty()) {
                int fd = dst.acquireFence.fds.front().get();
                sync_file_info info{};
                if (fd < 0 || ioctl(fd, SYNC_IOC_FILE_INFO, &info))
                    return error(Status::ILLEGAL_ARGUMENT);
                target.fence.reset(fcntl(fd, F_DUPFD_CLOEXEC, 0));
                if (!target.fence.ok()) return error(Status::INTERNAL_ERROR);
            }
            const bool fresh = !dst.buffer.fds.empty() || !dst.buffer.ints.empty();
            auto output = outputs.find(target.key);
            if (fresh != (output == outputs.end())) return error(Status::ILLEGAL_ARGUMENT);
            if (fresh) {
                target.output = std::make_shared<MidCameraOutput>();
                if (!target.output->importBuffer(dst.buffer, stream->second))
                    return error(Status::ILLEGAL_ARGUMENT);
            } else {
                target.output = output->second;
            }
        }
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
                                 bytes.size(), &still, &quality) || still != jpeg) {
            ALOGE("Rejected camera settings (%zu bytes)", bytes.size());
            return error(Status::ILLEGAL_ARGUMENT);
        }
        // Commit imports only after validating both targets and the request.
        for (size_t i = 0; i < job.count; ++i)
            outputs.emplace(job.targets[i].key, job.targets[i].output);
        if (!supplied.empty()) lastSettings.metadata = supplied;
        job.quality = still ? quality : 0;
        pending.push_back(std::move(job));
        changed.notify_one();
        return ScopedAStatus::ok();
    }

public:
    // These are hints, not cancellation. The worker already returns each
    // framework-owned output in order and holds no spare HAL buffers.
    ScopedAStatus signalStreamFlush(const std::vector<int32_t>&, int32_t) override {
        return active() ? ScopedAStatus::ok() : error(Status::INTERNAL_ERROR);
    }
    ScopedAStatus repeatingRequestEnd(int32_t, const std::vector<int32_t>&) override {
        return active() ? ScopedAStatus::ok() : error(Status::INTERNAL_ERROR);
    }
    ScopedAStatus switchToOffline(const std::vector<int32_t>&, CameraOfflineSessionInfo*,
                                 std::shared_ptr<ICameraOfflineSession>*) override {
        return reject();
    }
};

class MidCameraDevice final : public device::BnCameraDevice {
    const std::shared_ptr<IdleQueue> idle = std::make_shared<IdleQueue>();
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
        *out = supportsStream(config, StreamCheck::Query);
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
        std::unique_lock queueLock(idle->mutex);
        if (idle->inUse) return error(Status::CAMERA_IN_USE);
        auto fd = std::move(idle->fd);
        const bool reused = fd.ok();
        if (!reused) {
            fd.reset(::open(path.c_str(), O_RDWR | O_NONBLOCK | O_CLOEXEC));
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
        }
        auto session = ndk::SharedRefBase::make<Session>(std::move(fd), callback, idle, reused);
        // An inactive session still owns the fd and runs close() on failure.
        idle->inUse = true;
        queueLock.unlock();
        if (!session->active()) return error(Status::INTERNAL_ERROR);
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
