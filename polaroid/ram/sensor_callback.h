#pragma once
#include <aidl/android/hardware/sensors/BnSensorsCallback.h>

namespace aidl::android::hardware::sensors {
struct Callback final : BnSensorsCallback {
    ndk::ScopedAStatus onDynamicSensorsConnected(const std::vector<SensorInfo>&) override {
        return ndk::ScopedAStatus::ok();
    }
    ndk::ScopedAStatus onDynamicSensorsDisconnected(const std::vector<int32_t>&) override {
        return ndk::ScopedAStatus::ok();
    }
};
}
