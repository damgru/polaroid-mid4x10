// QEMU-only remote session checks for camera_provider_probe.cpp.
#pragma once
#include <aidl/android/hardware/camera/device/BnCameraDeviceCallback.h>
#include <aidl/android/hardware/camera/device/ICameraDeviceSession.h>
#include <fmq/AidlMessageQueue.h>

class SessionCallback final : public BnCameraDeviceCallback {
    ScopedAStatus notify(const std::vector<NotifyMsg>&) override {
        return ScopedAStatus::ok();
    }
    ScopedAStatus processCaptureResult(const std::vector<CaptureResult>&) override {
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
};

static bool check_sessions(const std::shared_ptr<ICameraDevice>& device) {
    using camera::common::Status;
    using aidl::android::hardware::common::fmq::SynchronizedReadWrite;
    using Descriptor = aidl::android::hardware::common::fmq::MQDescriptor<int8_t, SynchronizedReadWrite>;
    using Queue = android::AidlMessageQueue<int8_t, SynchronizedReadWrite>;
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
