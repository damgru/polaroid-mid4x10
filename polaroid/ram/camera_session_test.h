// QEMU-only remote session checks for camera_provider_probe.cpp.
#pragma once
#include <aidl/android/hardware/camera/device/BnCameraDeviceCallback.h>
#include <aidl/android/hardware/camera/device/ICameraDeviceSession.h>
#include <fmq/AidlMessageQueue.h>

#include <hardware/gralloc.h>
#include <chrono>
#include <condition_variable>
#include <cstdlib>
#include <mutex>

class SessionCallback final : public BnCameraDeviceCallback {
    std::mutex mutex;
    std::condition_variable changed;
    int32_t frame = -1, stream = -1;
    int64_t buffer = 0, timestamp = 0;
    bool complete = false, failed = false;

    bool validResult(const CaptureResult& r) const {
        if (r.frameNumber != frame || r.partialResult != 1 || r.fmqResultSize ||
            r.outputBuffers.size() != 1 || r.result.metadata.empty()) return false;
        const auto& out = r.outputBuffers.front();
        if (out.bufferId != buffer || out.streamId != stream || out.status != BufferStatus::OK ||
            !out.acquireFence.fds.empty() || !out.releaseFence.fds.empty()) return false;
        auto m = reinterpret_cast<const camera_metadata_t*>(r.result.metadata.data());
        size_t bytes = r.result.metadata.size();
        camera_metadata_ro_entry_t e;
        return bytes >= calculate_camera_metadata_size(0, 0) &&
               !validate_camera_metadata_structure(m, &bytes) && get_camera_metadata_size(m) == bytes &&
               !find_camera_metadata_ro_entry(m, ANDROID_SENSOR_TIMESTAMP, &e) &&
               e.type == TYPE_INT64 && e.count == 1 && e.data.i64[0] == timestamp;
    }

    ScopedAStatus notify(const std::vector<NotifyMsg>& messages) override {
        std::lock_guard lock(mutex);
        if (messages.size() != 1 || messages.front().getTag() != NotifyMsg::Tag::shutter || timestamp) {
            failed = true;
        } else {
            const auto& shutter = messages.front().get<NotifyMsg::Tag::shutter>();
            timestamp = shutter.timestamp;
            if (shutter.frameNumber != frame || timestamp <= 0) failed = true;
        }
        changed.notify_one();
        return ScopedAStatus::ok();
    }
    ScopedAStatus processCaptureResult(const std::vector<CaptureResult>& results) override {
        std::lock_guard lock(mutex);
        if (complete || !timestamp || results.size() != 1 || !validResult(results.front())) failed = true;
        complete = true;
        changed.notify_one();
        return ScopedAStatus::ok();
    }
    ScopedAStatus requestStreamBuffers(const std::vector<BufferRequest>&,
                                       std::vector<StreamBufferRet>* buffers,
                                       BufferRequestStatus* status) override {
        buffers->clear();
        *status = BufferRequestStatus::FAILED_ILLEGAL_ARGUMENTS;
        return ScopedAStatus::ok();
    }
    ScopedAStatus returnStreamBuffers(const std::vector<StreamBuffer>&) override {
        return ScopedAStatus::ok();
    }
public:
    void expect(int32_t number, int32_t streamId, int64_t bufferId) {
        std::lock_guard lock(mutex);
        frame = number;
        stream = streamId;
        buffer = bufferId;
        complete = false;
        timestamp = 0;
    }
    bool waitForResult() {
        std::unique_lock lock(mutex);
        return changed.wait_for(lock, std::chrono::seconds(5), [&] { return complete || failed; }) &&
               !failed;
    }
};

static bool check_preview_pixels(const android_ycbcr& view, int slot) {
    auto y = static_cast<const uint8_t*>(view.y);
    auto cb = static_cast<const uint8_t*>(view.cb);
    auto cr = static_cast<const uint8_t*>(view.cr);
    REQUIRE(y && cb && cr == cb + 1 && view.chroma_step == 2);
    REQUIRE(view.ystride >= 640 && view.cstride >= 640);
    for (int row = 0; row < 480; ++row) {
        for (int x = 0; x < 640; ++x)
            REQUIRE(y[row * view.ystride + x] == uint8_t(row + x + slot));
    }
    for (int row = 0; row < 240; ++row) {
        for (int x = 0; x < 640; x += 2) {
            REQUIRE(cb[row * view.cstride + x] == uint8_t(64 + row + slot));
            REQUIRE(cr[row * view.cstride + x] == uint8_t(192 + x + 1 + slot));
        }
    }
    return true;
}

static bool check_capture(ICameraDeviceSession& session, SessionCallback& callback, int32_t stream,
                          android::AidlMessageQueue<int8_t,
                              aidl::android::hardware::common::fmq::SynchronizedReadWrite>& queue) {
    const hw_module_t* module = nullptr;
    REQUIRE(!hw_get_module(GRALLOC_HARDWARE_MODULE_ID, &module) && module);
    auto hal = reinterpret_cast<const gralloc_module_t*>(module);
    struct Buffers {
        alloc_device_t* allocator = nullptr;
        buffer_handle_t handles[2]{};
        ~Buffers() {
            if (!allocator) return;
            for (auto h : handles) if (h) allocator->free(allocator, h);
            gralloc_close(allocator);
        }
    } buffers;
    REQUIRE(!gralloc_open(module, &buffers.allocator) && buffers.allocator && hal->lock_ycbcr);
    constexpr int usage = GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_HW_CAMERA_WRITE |
                          GRALLOC_USAGE_SW_WRITE_OFTEN | GRALLOC_USAGE_SW_READ_OFTEN;
    for (int slot = 0; slot < 2; ++slot) {
        auto& handle = buffers.handles[slot];
        int stride = 0;
        REQUIRE(!buffers.allocator->alloc(buffers.allocator, 640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888,
                                          usage, &handle, &stride));
        REQUIRE(handle && stride >= 640 && handle->numFds >= 2 && handle->numInts > 0);
        std::vector<CaptureRequest> batch(1);
        auto& req = batch.front();
        req.frameNumber = 1 + slot;
        req.inputBuffer.streamId = -1;
        REQUIRE(session.constructDefaultRequestSettings(RequestTemplate::PREVIEW, &req.settings).isOk());
        auto& settings = req.settings.metadata;
        REQUIRE(!settings.empty());
        if (slot) {
            REQUIRE(queue.write(reinterpret_cast<const int8_t*>(settings.data()), settings.size()));
            req.fmqSettingsSize = settings.size();
            settings.clear();
        }
        auto& out = req.outputBuffers.emplace_back();
        out.streamId = stream;
        out.bufferId = 101 + slot;
        for (int i = 0; i < handle->numFds; ++i) {
            int fd = dup(handle->data[i]);
            REQUIRE(fd >= 0);
            out.buffer.fds.emplace_back(fd);
        }
        const int* ints = handle->data + handle->numFds;
        out.buffer.ints.assign(ints, ints + handle->numInts);
        int32_t processed = 0;
        if (!slot) {
            ++out.streamId;
            REQUIRE(rejected(session.processCaptureRequest(batch, {}, &processed),
                             camera::common::Status::ILLEGAL_ARGUMENT));
            out.streamId = stream;
            req.fmqSettingsSize = settings.size();
            auto saved = std::move(settings);
            settings.clear();
            REQUIRE(rejected(session.processCaptureRequest(batch, {}, &processed),
                             camera::common::Status::ILLEGAL_ARGUMENT));
            req.fmqSettingsSize = 0;
            settings = std::move(saved);
        }
        callback.expect(req.frameNumber, stream, out.bufferId);
        REQUIRE(session.processCaptureRequest(batch, {}, &processed).isOk() && processed == 1);
        REQUIRE(callback.waitForResult() && queue.availableToRead() == 0);
        android_ycbcr view{};
        REQUIRE(!hal->lock_ycbcr(hal, handle, GRALLOC_USAGE_SW_READ_OFTEN, 0, 0, 640, 480, &view));
        bool valid = check_preview_pixels(view, slot);
        REQUIRE(!hal->unlock(hal, handle) && valid);
    }
    dprintf(1, "GC0329 Binder preview inline and FMQ pixels verified\n");
    return true;
}

static bool check_sessions(const std::shared_ptr<ICameraDevice>& device) {
    using camera::common::Status;
    using aidl::android::hardware::common::fmq::SynchronizedReadWrite;
    using Descriptor = aidl::android::hardware::common::fmq::MQDescriptor<int8_t, SynchronizedReadWrite>;
    using Queue = android::AidlMessageQueue<int8_t, SynchronizedReadWrite>;
    bool capture = std::getenv("MID_CAMERA_CAPTURE") != nullptr;
    if (capture) ProcessState::self()->startThreadPool();
    auto callback = ndk::SharedRefBase::make<SessionCallback>();
    std::shared_ptr<ICameraDeviceSession> first, second;
    REQUIRE(device->open(callback, &first).isOk() && first && first->isRemote());
    int32_t version = 0;
    std::string hash;
    REQUIRE(first->getInterfaceVersion(&version).isOk() && version == 4);
    REQUIRE(first->getInterfaceHash(&hash).isOk() && hash == ICameraDeviceSession::hash);
    REQUIRE(rejected(device->open(callback, &second), Status::CAMERA_IN_USE) && !second);

    Descriptor requests, results;
    REQUIRE(first->getCaptureRequestMetadataQueue(&requests).isOk());
    REQUIRE(first->getCaptureResultMetadataQueue(&results).isOk());
    for (auto desc : {&requests, &results}) {
        REQUIRE(desc->quantum == 1 && desc->flags == android::hardware::kSynchronizedReadWrite);
    }
    Queue request(requests, false), result(results, false);
    for (auto queue : {&request, &result}) {
        REQUIRE(queue->isValid() && queue->getQuantumCount() == 16384);
        REQUIRE(queue->availableToRead() == 0 && queue->availableToWrite() == 16384);
    }
    // With no captures in flight, exercise both mappings before flushing.
    // Distinct bytes and counters detect aliasing of either data or indices.
    const int8_t a = 37, b = 91;
    int8_t readback = 0;
    REQUIRE(request.write(&a, 1) && result.availableToRead() == 0);
    REQUIRE(result.write(&b, 1) && request.availableToRead() == 1);
    REQUIRE(request.read(&readback, 1) && readback == a && result.availableToRead() == 1);
    REQUIRE(result.read(&readback, 1) && readback == b);
    REQUIRE(request.availableToRead() == 0 && result.availableToRead() == 0);

    for (auto type : {RequestTemplate::PREVIEW, RequestTemplate::STILL_CAPTURE}) {
        CameraMetadata packet;
        REQUIRE(first->constructDefaultRequestSettings(type, &packet).isOk());
        int still = -1, quality = -1;
        REQUIRE(mid_camera_settings(reinterpret_cast<const camera_metadata_t*>(packet.metadata.data()),
                                    packet.metadata.size(), &still, &quality));
        REQUIRE(still == (type == RequestTemplate::STILL_CAPTURE) && quality == 95);
    }
    std::vector<HalStream> streams;
    REQUIRE(rejected(first->configureStreams({}, &streams), Status::ILLEGAL_ARGUMENT) && streams.empty());
    using aidl::android::hardware::graphics::common::BufferUsage;
    using aidl::android::hardware::graphics::common::PixelFormat;
    using Profile = camera::metadata::RequestAvailableDynamicRangeProfilesMap;
    StreamConfiguration config;
    config.operationMode = StreamConfigurationMode::NORMAL_MODE;
    auto& output = config.streams.emplace_back();
    output.id = 7;
    output.streamType = StreamType::OUTPUT;
    output.width = 640;
    output.height = 480;
    output.format = PixelFormat::YCBCR_420_888;
    output.groupId = -1;
    output.colorSpace = -1;
    output.dynamicRangeProfile = Profile::ANDROID_REQUEST_AVAILABLE_DYNAMIC_RANGE_PROFILES_MAP_STANDARD;

    auto supports = [&](const StreamConfiguration& candidate, bool expected) {
        bool basic = !expected, settings = !expected;
        return device->isStreamCombinationSupported(candidate, &basic).isOk() && basic == expected &&
               device->isStreamCombinationWithSettingsSupported(candidate, &settings).isOk() &&
               settings == expected;
    };
    auto negotiated = [&](const std::vector<HalStream>& reply) {
        return reply.size() == 1 && reply[0].id == output.id && reply[0].maxBuffers == 2 &&
               reply[0].overrideFormat == PixelFormat::YCBCR_420_888 &&
               reply[0].producerUsage == BufferUsage::CPU_WRITE_OFTEN;
    };
    REQUIRE(supports(config, true));
    REQUIRE(first->configureStreams(config, &streams).isOk() && negotiated(streams));
    for (int i = 0; i < 7; ++i) {
        auto bad = config;
        switch (i) {
            case 0: bad.streams[0].width = 638; break;
            case 1: bad.streams[0].height = 478; break;
            case 2: bad.streams[0].rotation = StreamRotation::ROTATION_90; break;
            case 3: bad.streams.push_back(output); bad.streams.back().id++; break;
            case 4: bad.streams[0].usage = BufferUsage::PROTECTED; break;
            case 5: bad.streams[0].format = PixelFormat::BLOB; break;
            case 6: bad.streams[0].streamType = StreamType::INPUT; break;
        }
        REQUIRE(supports(bad, false));
        bad.streamConfigCounter = ++config.streamConfigCounter;
        REQUIRE(rejected(first->configureStreams(bad, &streams), Status::ILLEGAL_ARGUMENT));
        ConfigureStreamsRet invalid;
        bad.streamConfigCounter = ++config.streamConfigCounter;
        REQUIRE(rejected(first->configureStreamsV2(bad, &invalid), Status::ILLEGAL_ARGUMENT));
    }
    output.id = 23;
    output.format = PixelFormat::IMPLEMENTATION_DEFINED;
    ++config.streamConfigCounter;
    REQUIRE(supports(config, true));
    ConfigureStreamsRet reply;
    REQUIRE(first->configureStreamsV2(config, &reply).isOk() && negotiated(reply.halStreams));
    if (capture) REQUIRE(check_capture(*first, *callback, output.id, request));
    REQUIRE(first->flush().isOk());
    REQUIRE(first->close().isOk());
    REQUIRE(rejected(first->flush(), Status::INTERNAL_ERROR));
    REQUIRE(rejected(first->configureStreams(config, &streams), Status::INTERNAL_ERROR));
    REQUIRE(rejected(first->configureStreamsV2(config, &reply), Status::INTERNAL_ERROR));
    REQUIRE(device->open(callback, &second).isOk() && second && second->isRemote());
    REQUIRE(rejected(first->flush(), Status::INTERNAL_ERROR));
    config.streamConfigCounter = 0;
    REQUIRE(second->configureStreams(config, &streams).isOk() && negotiated(streams));
    output.id = 31;
    output.format = PixelFormat::YCBCR_420_888;
    ++config.streamConfigCounter;
    REQUIRE(second->configureStreamsV2(config, &reply).isOk() && negotiated(reply.halStreams));
    REQUIRE(second->flush().isOk() && second->close().isOk());
    return true;
}
