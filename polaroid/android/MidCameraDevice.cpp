// SPDX-License-Identifier: Apache-2.0
// GC0329 discovery and request templates only. No stream session is exposed.
#include "MidCameraMetadata.h"

#include <aidl/android/hardware/camera/common/Status.h>
#include <aidl/android/hardware/camera/device/BnCameraDevice.h>
#include <memory>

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

class MidCameraDevice final : public device::BnCameraDevice {
public:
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
        if (type != device::RequestTemplate::PREVIEW && type != device::RequestTemplate::STILL_CAPTURE) {
            if (out) out->metadata.clear();
            return error(Status::ILLEGAL_ARGUMENT);
        }
        return packet(mid_camera_request(type == device::RequestTemplate::STILL_CAPTURE), out);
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
        // open() has no OPERATION_NOT_SUPPORTED status. Session creation fails
        // until the capture pipeline can supply a real ICameraDeviceSession.
        return error(callback ? Status::INTERNAL_ERROR : Status::ILLEGAL_ARGUMENT);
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

std::shared_ptr<aidl::android::hardware::camera::device::ICameraDevice> mid_camera_device() {
    return ndk::SharedRefBase::make<MidCameraDevice>();
}
