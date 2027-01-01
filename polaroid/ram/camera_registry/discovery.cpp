// SPDX-License-Identifier: Apache-2.0
// Guest without the virtual CIF module. Registration must work even when
// the sensor is absent, and the provider must not advertise a camera.
#include <aidl/android/hardware/camera/provider/ICameraProvider.h>
#include <aidl/android/hardware/camera/common/Status.h>
#include <android/binder_manager.h>
#include <unistd.h>

namespace camera = aidl::android::hardware::camera;
using camera::provider::ICameraProvider;

int main() {
    constexpr char name[] = "android.hardware.camera.provider.ICameraProvider/internal/0";
    if (getuid() != 2000 || !AServiceManager_isDeclared(name)) return 40;
    ndk::SpAIBinder binder;
    for (int i = 0; i < 80 && !binder.get(); ++i) {
        binder = ndk::SpAIBinder(AServiceManager_checkService(name));
        if (!binder.get()) usleep(50000);
    }
    if (!binder.get() || !AIBinder_isRemote(binder.get())) return 41;
    auto provider = ICameraProvider::fromBinder(binder);
    if (!provider || !provider->isRemote()) return 42;
    int32_t version = 0;
    std::string hash;
    if (!provider->getInterfaceVersion(&version).isOk() || version != 4 ||
        !provider->getInterfaceHash(&hash).isOk() || hash != ICameraProvider::hash) return 43;
    std::vector<std::string> ids;
    if (!provider->getCameraIdList(&ids).isOk() || !ids.empty()) return 44;
    std::shared_ptr<camera::device::ICameraDevice> device;
    auto status = provider->getCameraDeviceInterface("device@1.4/internal/1", &device);
    if (device || status.getExceptionCode() != EX_SERVICE_SPECIFIC ||
        status.getServiceSpecificError() != static_cast<int32_t>(camera::common::Status::ILLEGAL_ARGUMENT))
        return 45;
    return 0;
}
