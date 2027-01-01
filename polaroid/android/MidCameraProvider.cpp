// SPDX-License-Identifier: Apache-2.0
// Isolated discovery provider. Only the simulated GC0329 graph is supported.
#include <aidl/android/hardware/camera/common/Status.h>
#include <aidl/android/hardware/camera/provider/BnCameraProvider.h>
#include <cstring>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <mutex>
#include <sys/ioctl.h>
#include <unistd.h>

namespace camera = aidl::android::hardware::camera;
using ndk::ScopedAStatus;
std::shared_ptr<camera::device::ICameraDevice> mid_camera_device(const char* path);

namespace {
using namespace camera::provider;
constexpr char kFront[] = "device@1.4/internal/1";

bool hasCapture(const char* path) {
    int fd = open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return false;
    v4l2_capability cap{};
    v4l2_format fmt{};
    fmt.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
    auto& pix = fmt.fmt.pix_mp;
    pix.width = 640;
    pix.height = 480;
    pix.pixelformat = V4L2_PIX_FMT_NV12M;
    pix.field = V4L2_FIELD_NONE;
    constexpr unsigned required = V4L2_CAP_VIDEO_CAPTURE_MPLANE | V4L2_CAP_STREAMING;
    bool ok = !ioctl(fd, VIDIOC_QUERYCAP, &cap) &&
              !memcmp(cap.driver, "virtual-cif", sizeof("virtual-cif")) &&
              (cap.device_caps & required) == required &&
              !ioctl(fd, VIDIOC_TRY_FMT, &fmt) && pix.width == 640 && pix.height == 480 &&
              pix.pixelformat == V4L2_PIX_FMT_NV12M && pix.num_planes == 2;
    close(fd);
    return ok;
}

ScopedAStatus invalid() {
    return ScopedAStatus::fromServiceSpecificError(
            static_cast<int32_t>(camera::common::Status::ILLEGAL_ARGUMENT));
}

class Provider final : public BnCameraProvider {
    const std::shared_ptr<camera::device::ICameraDevice> front;
    std::mutex mutex;
    std::shared_ptr<ICameraProviderCallback> callback;
public:
    explicit Provider(const char* path) : front(hasCapture(path) ? mid_camera_device(path) : nullptr) {}

    ScopedAStatus setCallback(const std::shared_ptr<ICameraProviderCallback>& cb) override {
        if (!cb) return invalid();
        std::lock_guard lock(mutex);
        callback = cb;
        return ScopedAStatus::ok();
    }
    ScopedAStatus getCameraIdList(std::vector<std::string>* ids) override {
        ids->clear();
        if (front) ids->emplace_back(kFront);
        return ScopedAStatus::ok();
    }
    ScopedAStatus getCameraDeviceInterface(const std::string& id,
            std::shared_ptr<camera::device::ICameraDevice>* out) override {
        if (!front || id != kFront) return invalid();
        *out = front;
        return ScopedAStatus::ok();
    }
    ScopedAStatus getVendorTags(std::vector<camera::common::VendorTagSection>* tags) override {
        tags->clear();
        return ScopedAStatus::ok();
    }
    ScopedAStatus notifyDeviceStateChange(int64_t) override { return ScopedAStatus::ok(); }
    ScopedAStatus getConcurrentCameraIds(std::vector<ConcurrentCameraIdCombination>* ids) override {
        ids->clear();
        return ScopedAStatus::ok();
    }
    ScopedAStatus isConcurrentStreamCombinationSupported(
            const std::vector<CameraIdAndStreamCombination>&, bool* out) override {
        *out = false;
        return ScopedAStatus::ok();
    }
};
}  // namespace

std::shared_ptr<camera::provider::ICameraProvider> mid_camera_provider(const char* path) {
    return ndk::SharedRefBase::make<Provider>(path);
}
