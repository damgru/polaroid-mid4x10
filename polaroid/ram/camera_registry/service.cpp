// SPDX-License-Identifier: Apache-2.0
#include <aidl/android/hardware/camera/provider/ICameraProvider.h>
#include <android/binder_manager.h>
#include <android/binder_process.h>

using aidl::android::hardware::camera::provider::ICameraProvider;
std::shared_ptr<ICameraProvider> mid_camera_provider(const char* path);

int main() {
    if (!ABinderProcess_setThreadPoolMaxThreadCount(2)) return 1;
    auto provider = mid_camera_provider("/dev/video0");
    std::string name = std::string(ICameraProvider::descriptor) + "/internal/0";
    if (AServiceManager_addService(provider->asBinder().get(), name.c_str()) != STATUS_OK)
        return 2;
    ABinderProcess_joinThreadPool();
    return 3;
}
