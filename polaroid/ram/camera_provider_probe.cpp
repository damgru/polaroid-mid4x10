// Isolated Android Binder guest. No production service registration.
#include "../android/MidCameraMetadata.h"
#include <aidl/android/hardware/camera/common/Status.h>
#include <aidl/android/hardware/camera/provider/BnCameraProviderCallback.h>
#include <aidl/android/hardware/camera/provider/ICameraProvider.h>
#include <cstdio>
#include <android-base/unique_fd.h>
#include <linux/sync_file.h>
#include <sys/ioctl.h>
#include <sys/sysmacros.h>
#include <fcntl.h>
#include <thread>
#include <atomic>

#define REQUIRE(test) do { if (!(test)) { \
    dprintf(1, "Camera Binder failure %d: %s\n", __LINE__, #test); return false; \
} } while (0)
#include "hal_guest.h"

namespace camera = aidl::android::hardware::camera;
using namespace camera::provider;
using namespace camera::device;
using ndk::ScopedAStatus;
std::shared_ptr<ICameraProvider> mid_camera_provider(const char* path);

class Callback final : public BnCameraProviderCallback {
    ScopedAStatus cameraDeviceStatusChange(const std::string&, camera::common::CameraDeviceStatus) override {
        return ScopedAStatus::ok();
    }
    ScopedAStatus physicalCameraDeviceStatusChange(const std::string&, const std::string&,
                                                  camera::common::CameraDeviceStatus) override {
        return ScopedAStatus::ok();
    }
    ScopedAStatus torchModeStatusChange(const std::string&, camera::common::TorchModeStatus) override {
        return ScopedAStatus::ok();
    }
};

static bool rejected(const ScopedAStatus& result, camera::common::Status status) {
    return result.getExceptionCode() == EX_SERVICE_SPECIFIC &&
           result.getServiceSpecificError() == static_cast<int32_t>(status);
}

static std::atomic<int> armed{0};
static void arm_frame() { ++armed; }

// QEMU fixture backed by a real kernel dma_fence and sync_file.
class TestFence {
    android::base::unique_fd control;
public:
    TestFence() {
        if (getenv("MID_CAMERA_FENCES"))
            control.reset(open("/dev/mid_camera_fence", O_RDWR | O_CLOEXEC));
    }
    int exportFd() const { return ioctl(control.get(), _IO('M', 1), 0); }
    bool signal(bool success) const {
        return !ioctl(control.get(), success ? _IO('M', 2) : _IO('M', 3), 0);
    }
    static int status(int fd) {
        sync_file_info info{};
        return ioctl(fd, SYNC_IOC_FILE_INFO, &info) ? -EBADF : info.status;
    }
};

#include "camera_binder_jpeg.h"
#include "camera_session_test.h"

static bool check() {
    using camera::common::Status;
    auto provider = remoteHal<ICameraProvider>();
    REQUIRE(provider && provider->isRemote());
    REQUIRE(provider->setCallback(ndk::SharedRefBase::make<Callback>()).isOk());
    int32_t version = 0;
    std::string hash;
    REQUIRE(provider->getInterfaceVersion(&version).isOk() && version == 4);
    REQUIRE(provider->getInterfaceHash(&hash).isOk() && hash == ICameraProvider::hash);
    std::vector<std::string> ids;
    REQUIRE(provider->getCameraIdList(&ids).isOk());
    REQUIRE(ids.size() == 1 && ids[0] == "device@1.4/internal/1");
    std::vector<ConcurrentCameraIdCombination> concurrent;
    REQUIRE(provider->getConcurrentCameraIds(&concurrent).isOk() && concurrent.empty());
    std::vector<camera::common::VendorTagSection> tags;
    REQUIRE(provider->getVendorTags(&tags).isOk() && tags.empty());
    std::shared_ptr<ICameraDevice> device;
    REQUIRE(rejected(provider->getCameraDeviceInterface("device@1.4/internal/0", &device),
                     Status::ILLEGAL_ARGUMENT) && !device);
    REQUIRE(provider->getCameraDeviceInterface(ids[0], &device).isOk() && device && device->isRemote());
    REQUIRE(device->getInterfaceVersion(&version).isOk() && version == 4);
    REQUIRE(device->getInterfaceHash(&hash).isOk() && hash == ICameraDevice::hash);
    camera::common::CameraResourceCost cost;
    REQUIRE(device->getResourceCost(&cost).isOk() && cost.resourceCost == 100 &&
            cost.conflictingDevices.empty());
    CameraMetadata packet;
    REQUIRE(device->getCameraCharacteristics(&packet).isOk());
    auto m = reinterpret_cast<const camera_metadata_t*>(packet.metadata.data());
    size_t bytes = packet.metadata.size();
    REQUIRE(m && !validate_camera_metadata_structure(m, &bytes));
    REQUIRE(get_camera_metadata_compact_size(m) == bytes);
    camera_metadata_ro_entry_t e;
    REQUIRE(!find_camera_metadata_ro_entry(m, ANDROID_LENS_FACING, &e));
    REQUIRE(e.count == 1 && e.type == TYPE_BYTE && e.data.u8[0] == ANDROID_LENS_FACING_FRONT);
    REQUIRE(!find_camera_metadata_ro_entry(m, ANDROID_SENSOR_ORIENTATION, &e));
    REQUIRE(e.count == 1 && e.type == TYPE_INT32 && e.data.i32[0] == 0);
    REQUIRE(!find_camera_metadata_ro_entry(m, ANDROID_SENSOR_INFO_PIXEL_ARRAY_SIZE, &e));
    REQUIRE(e.count == 2 && e.type == TYPE_INT32 && e.data.i32[0] == 640 && e.data.i32[1] == 480);
    for (auto type : {RequestTemplate::PREVIEW, RequestTemplate::STILL_CAPTURE}) {
        REQUIRE(device->constructDefaultRequestSettings(type, &packet).isOk());
        int still, quality;
        REQUIRE(mid_camera_settings(reinterpret_cast<const camera_metadata_t*>(packet.metadata.data()),
                                    packet.metadata.size(), &still, &quality));
        REQUIRE(still == (type == RequestTemplate::STILL_CAPTURE) && quality == 95);
    }
    REQUIRE(rejected(device->constructDefaultRequestSettings(RequestTemplate::MANUAL, &packet),
                     Status::ILLEGAL_ARGUMENT));
    REQUIRE(rejected(device->setTorchMode(true), Status::OPERATION_NOT_SUPPORTED));
    bool supported = true;
    REQUIRE(device->isStreamCombinationSupported({}, &supported).isOk() && !supported);
    if (getenv("MID_CAMERA_CAPTURE")) {
        // Only the QEMU client drives the synthetic frame interrupts.
        // The unprivileged HAL waits for V4L2 readiness like a physical sensor.
        const int interrupts = kPreviewFrames + 2 + (getenv("MID_CAMERA_JPEG") ? 4 : 0);
        int delivered = 0;
        std::atomic<bool> done{false};
        std::thread sensor([&] {
            while (!done && delivered < interrupts) {
                usleep(2000);
                if (delivered >= armed) continue;
                int fd = open("/sys/module/mid4x10_camera_test/parameters/frame", O_WRONLY);
                if (fd < 0) return;
                char slot = '0' + (delivered % 2);
                if (write(fd, &slot, 1) == 1) ++delivered;
                close(fd);
            }
        });
        bool ok = check_sessions(device);
        done = true;
        sensor.join();
        REQUIRE(ok && delivered == interrupts);
        dprintf(1, "GC0329 AIDL preview pixels and shutter verified\n");
    } else {
        REQUIRE(check_sessions(device));
    }
    dprintf(1, "GC0329 AIDL V4 exclusive camera session verified\n");
    dprintf(1, "GC0329 AIDL VGA preview buffers verified\n");
    dprintf(1, "GC0329 AIDL V4 remote provider and device verified\n");
    return true;
}

extern "C" int camera_provider_ready() {
    REQUIRE(!chown("/dev/video0", 1000, 1000) && !chmod("/dev/video0", 0600));
    if (getenv("MID_CAMERA_FENCES")) {
        android::base::unique_fd dev(open("/sys/class/misc/mid_camera_fence/dev", O_RDONLY));
        char text[48]{};
        unsigned majorId, minorId;
        REQUIRE(dev.ok() && read(dev.get(), text, sizeof(text) - 1) > 0);
        REQUIRE(sscanf(text, "%u:%u", &majorId, &minorId) == 2 && majorId == 10);
        REQUIRE(!mknod("/dev/mid_camera_fence", S_IFCHR | 0600, makedev(majorId, minorId)));
    }
    return serve([] {
        auto absent = mid_camera_provider("/dev/absent-camera");
        std::vector<std::string> ids;
        if (!absent->getCameraIdList(&ids).isOk() || !ids.empty()) _exit(8);
        return mid_camera_provider("/dev/video0");
    }, check);
}
