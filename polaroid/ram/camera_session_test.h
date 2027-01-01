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
    REQUIRE(first->flush().isOk());
    REQUIRE(first->close().isOk());
    REQUIRE(rejected(first->flush(), Status::INTERNAL_ERROR));
    REQUIRE(device->open(callback, &second).isOk() && second && second->isRemote());
    REQUIRE(rejected(first->flush(), Status::INTERNAL_ERROR));
    REQUIRE(second->flush().isOk() && second->close().isOk());
    return true;
}
