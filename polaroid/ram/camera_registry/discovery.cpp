// SPDX-License-Identifier: Apache-2.0
// Standalone test client for the platform service manager in the SD guest.
#include <aidl/android/hardware/camera/common/Status.h>
#include <aidl/android/hardware/camera/device/BnCameraDeviceCallback.h>
#include <aidl/android/hardware/camera/device/ICameraDeviceSession.h>
#include <aidl/android/hardware/camera/provider/ICameraProvider.h>
#include <android/binder_manager.h>
#include <android/binder_process.h>
#include <fmq/AidlMessageQueue.h>
#include <hardware/gralloc.h>
#include <android-base/unique_fd.h>
#include <cros_gralloc/cros_gralloc_helpers.h>
#include <fcntl.h>
#include <linux/dma-heap.h>
#include <sys/ioctl.h>
#include <system/camera_metadata.h>
#include <chrono>
#include <condition_variable>
#include <cstring>
#include <mutex>
#include <unistd.h>

namespace camera = aidl::android::hardware::camera;
using camera::provider::ICameraProvider;

using namespace camera::device;
using aidl::android::hardware::graphics::common::BufferUsage;
using aidl::android::hardware::graphics::common::PixelFormat;
using ndk::ScopedAStatus;

using aidl::android::hardware::common::fmq::SynchronizedReadWrite;
using Results = android::AidlMessageQueue<int8_t, SynchronizedReadWrite>;
constexpr int kStream = 7;
constexpr int kBuffer = 101;

class Callback final : public BnCameraDeviceCallback {
    std::mutex mutex;
    std::condition_variable changed;
    int32_t frame = 0;
    int64_t shutter = 0, last = 0;
    bool complete = false, failed = false;

    ScopedAStatus notify(const std::vector<NotifyMsg>& events) override {
        std::lock_guard lock(mutex);
        if (events.size() != 1 || events.front().getTag() != NotifyMsg::Tag::shutter ||
            shutter || complete) {
            failed = true;
        } else {
            const auto& event = events.front().get<NotifyMsg::Tag::shutter>();
            shutter = event.timestamp;
            if (event.frameNumber != frame || shutter <= last) failed = true;
        }
        changed.notify_one();
        return ScopedAStatus::ok();
    }
    ScopedAStatus processCaptureResult(const std::vector<CaptureResult>& results) override {
        std::lock_guard lock(mutex);
        if (complete || !shutter || results.size() != 1 || !valid(results.front())) failed = true;
        complete = true;
        changed.notify_one();
        return ScopedAStatus::ok();
    }
    bool valid(const CaptureResult& r) const {
        if (r.frameNumber != frame || r.partialResult != 1 || r.outputBuffers.size() != 1 ||
            !r.result.metadata.empty() || !queue || r.fmqResultSize <= 0 ||
            r.fmqResultSize != static_cast<int64_t>(queue->availableToRead())) return false;
        const auto& out = r.outputBuffers.front();
        if (out.streamId != kStream || out.bufferId != kBuffer || out.status != BufferStatus::OK ||
            !out.acquireFence.fds.empty() || !out.releaseFence.fds.empty()) return false;
        size_t bytes = r.fmqResultSize;
        std::vector<int8_t> data(bytes);
        if (!queue->read(data.data(), bytes)) return false;
        const auto* packet = reinterpret_cast<const camera_metadata_t*>(data.data());
        camera_metadata_ro_entry_t e;
        return bytes >= calculate_camera_metadata_size(0, 0) &&
               !validate_camera_metadata_structure(packet, &bytes) && get_camera_metadata_size(packet) == bytes &&
               !find_camera_metadata_ro_entry(packet, ANDROID_SENSOR_TIMESTAMP, &e) &&
               e.type == TYPE_INT64 && e.count == 1 && e.data.i64[0] == shutter;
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
    std::unique_ptr<Results> queue;
public:
    bool connect(ICameraDeviceSession& session) {
        aidl::android::hardware::common::fmq::MQDescriptor<int8_t, SynchronizedReadWrite> desc;
        if (!session.getCaptureResultMetadataQueue(&desc).isOk()) return false;
        std::lock_guard lock(mutex);
        queue = std::make_unique<Results>(desc, false);
        return queue->isValid() && !queue->availableToRead();
    }
    void expect(int32_t number) {
        std::lock_guard lock(mutex);
        last = shutter;
        shutter = 0;
        frame = number;
        complete = false;
    }
    bool wait() {
        std::unique_lock lock(mutex);
        return changed.wait_for(lock, std::chrono::seconds(5), [&] { return complete || failed; }) &&
               !failed && !queue->availableToRead();
    }
};

template <typename T>
static bool remoteV4(const std::shared_ptr<T>& remote) {
    int32_t version = 0;
    std::string hash;
    return remote && remote->isRemote() && remote->getInterfaceVersion(&version).isOk() &&
           version == 4 && remote->getInterfaceHash(&hash).isOk() && hash == T::hash;
}

static bool configure(ICameraDeviceSession& session) {
    using Profile = camera::metadata::RequestAvailableDynamicRangeProfilesMap;
    StreamConfiguration config;
    config.operationMode = StreamConfigurationMode::NORMAL_MODE;
    auto& output = config.streams.emplace_back();
    output.id = kStream;
    output.streamType = StreamType::OUTPUT;
    output.width = 640;
    output.height = 480;
    output.format = PixelFormat::YCBCR_420_888;
    output.groupId = -1;
    output.colorSpace = -1;
    output.dynamicRangeProfile = Profile::ANDROID_REQUEST_AVAILABLE_DYNAMIC_RANGE_PROFILES_MAP_STANDARD;
    ConfigureStreamsRet reply;
    if (!session.configureStreamsV2(config, &reply).isOk() || reply.halStreams.size() != 1) return false;
    const auto& stream = reply.halStreams.front();
    return stream.id == output.id && stream.overrideFormat == output.format &&
           stream.producerUsage == BufferUsage::CPU_WRITE_OFTEN && stream.maxBuffers == 2;
}

// Match the alternating NV12 slots written by the virtual CIF frame timer.
static bool matches(const android_ycbcr& view, int slot) {
    auto y = static_cast<const uint8_t*>(view.y);
    auto cb = static_cast<const uint8_t*>(view.cb);
    auto cr = static_cast<const uint8_t*>(view.cr);
    if (!y || !cb || cr != cb + 1 || view.chroma_step != 2 ||
        view.ystride < 640 || view.cstride < 640) return false;
    for (int row = 0; row < 480; ++row)
        for (int x = 0; x < 640; ++x)
            if (y[row * view.ystride + x] != uint8_t(row + x + slot)) return false;
    for (int row = 0; row < 240; ++row)
        for (int x = 0; x < 640; x += 2)
            if (cb[row * view.cstride + x] != uint8_t(64 + row + slot) ||
                cr[row * view.cstride + x] != uint8_t(192 + x + 1 + slot)) return false;
    return true;
}

static int capture(ICameraDeviceSession& session, Callback& callback) {
    if (!callback.connect(session)) return 52;
    const hw_module_t* module = nullptr;
    if (hw_get_module(GRALLOC_HARDWARE_MODULE_ID, &module) || !module) return 53;
    auto hal = reinterpret_cast<const gralloc_module_t*>(module);
    if (!hal->registerBuffer || !hal->unregisterBuffer || !hal->lock_ycbcr || !hal->unlock) return 54;
    // The test client has no modesetting access. Use one system DMA-BUF
    // with the exact two-plane layout accepted by the VKMS render mapper.
    android::base::unique_fd heap(open("/dev/dma_heap/system", O_RDONLY | O_CLOEXEC));
    dma_heap_allocation_data alloc{};
    alloc.len = 640 * 768;  // 720 rows padded to a multiple of 64
    alloc.fd_flags = O_RDWR | O_CLOEXEC;
    if (!heap.ok() || ioctl(heap.get(), DMA_HEAP_IOCTL_ALLOC, &alloc)) return 55;
    android::base::unique_fd y(alloc.fd), uv(dup(y.get()));
    if (!uv.ok()) return 57;
    cros_gralloc_handle buffer{};
    buffer.version = sizeof(native_handle_t);
    buffer.magic = cros_gralloc_magic;
    buffer.numFds = buffer.num_planes = 2;
    buffer.numInts = (sizeof(buffer) - sizeof(native_handle_t)) / sizeof(int) - 2;
    buffer.fds[0] = y.get();
    buffer.fds[1] = uv.get();
    buffer.id = kBuffer;
    buffer.width = buffer.pixel_stride = buffer.strides[0] = buffer.strides[1] = 640;
    buffer.height = 480;
    buffer.offsets[1] = buffer.sizes[0] = 640 * 480;
    buffer.sizes[1] = 640 * 240;
    buffer.total_size = alloc.len;
    buffer.format = DRM_FORMAT_NV12;
    buffer.droid_format = HAL_PIXEL_FORMAT_YCbCr_420_888;
    buffer.usage = GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_HW_CAMERA_WRITE |
                   GRALLOC_USAGE_SW_WRITE_OFTEN | GRALLOC_USAGE_SW_READ_OFTEN;
    buffer.use_flags = BO_USE_TEXTURE | BO_USE_CAMERA_WRITE | BO_USE_SW_WRITE_OFTEN | BO_USE_SW_READ_OFTEN;
    if (hal->registerBuffer(hal, &buffer)) return 64;
    struct Registration {
        const gralloc_module_t* hal;
        buffer_handle_t handle;
        ~Registration() { hal->unregisterBuffer(hal, handle); }
    } out{hal, &buffer};
    for (int slot = 0; slot < 2; ++slot) {
        std::vector<CaptureRequest> batch(1);
        auto& req = batch.front();
        req.frameNumber = slot + 1;
        req.inputBuffer.streamId = -1;
        auto& dst = req.outputBuffers.emplace_back();
        dst.streamId = kStream;
        dst.bufferId = kBuffer;
        // Reuse both the imported handle and the previous settings on frame two.
        if (!slot) {
            if (!session.constructDefaultRequestSettings(RequestTemplate::PREVIEW, &req.settings).isOk())
                return 56;
            auto h = out.handle;
            if (h->numFds != 2 || h->numInts <= 0) return 57;
            for (int i = 0; i < h->numFds; ++i) {
                int fd = dup(h->data[i]);
                if (fd < 0) return 57;
                dst.buffer.fds.emplace_back(fd);
            }
            const int* ints = h->data + h->numFds;
            dst.buffer.ints.assign(ints, ints + h->numInts);
        }
        callback.expect(req.frameNumber);
        int32_t count = 0;
        if (!session.processCaptureRequest(batch, {}, &count).isOk() || count != 1) return 58;
        if (!callback.wait()) return 59;
        android_ycbcr view{};
        if (hal->lock_ycbcr(hal, out.handle, GRALLOC_USAGE_SW_READ_OFTEN, 0, 0, 640, 480, &view))
            return 60;
        const bool ok = matches(view, slot);
        if (hal->unlock(hal, out.handle) || !ok) return 61 + slot;
    }
    return session.flush().isOk() ? 0 : 63;
}

int main(int argc, char** argv) {
    const bool frames = argc == 2 && !strcmp(argv[1], "--capture");
    const bool cif = frames || (argc == 2 && !strcmp(argv[1], "--cif"));
    if (argc != 1 && !cif) return 39;
    constexpr char name[] = "android.hardware.camera.provider.ICameraProvider/internal/0";
    if (getuid() != (cif ? 1047u : 2000u) || !AServiceManager_isDeclared(name)) return 40;
    ndk::SpAIBinder binder;
    for (int i = 0; i < 80 && !binder.get(); ++i) {
        binder = ndk::SpAIBinder(AServiceManager_checkService(name));
        if (!binder.get()) usleep(50000);
    }
    if (!binder.get() || !AIBinder_isRemote(binder.get())) return 41;
    auto provider = ICameraProvider::fromBinder(binder);
    if (!provider || !provider->isRemote()) return 42;
    if (!remoteV4(provider)) return 43;
    constexpr char front[] = "device@1.4/internal/1";
    std::vector<std::string> ids;
    if (!provider->getCameraIdList(&ids).isOk()) return 44;
    if (cif ? (ids.size() != 1 || ids.front() != front) : !ids.empty()) return 44;
    std::shared_ptr<ICameraDevice> device;
    auto status = provider->getCameraDeviceInterface(cif ? "device@1.4/internal/0" : front, &device);
    if (device || status.getExceptionCode() != EX_SERVICE_SPECIFIC ||
        status.getServiceSpecificError() != static_cast<int32_t>(camera::common::Status::ILLEGAL_ARGUMENT))
        return 45;
    if (!cif) return 0;
    if (!provider->getCameraDeviceInterface(front, &device).isOk() || !remoteV4(device)) return 46;
    CameraMetadata packet;
    if (!device->getCameraCharacteristics(&packet).isOk()) return 47;
    const auto* m = reinterpret_cast<const camera_metadata_t*>(packet.metadata.data());
    const size_t bytes = packet.metadata.size();
    camera_metadata_ro_entry_t e;
    if (bytes < calculate_camera_metadata_size(0, 0) || validate_camera_metadata_structure(m, &bytes) ||
        get_camera_metadata_size(m) != bytes || find_camera_metadata_ro_entry(m, ANDROID_LENS_FACING, &e) ||
        e.type != TYPE_BYTE || e.count != 1 || e.data.u8[0] != ANDROID_LENS_FACING_FRONT) return 48;
    if (frames) ABinderProcess_startThreadPool();
    auto cb = ndk::SharedRefBase::make<Callback>();
    std::shared_ptr<ICameraDeviceSession> session;
    if (!device->open(cb, &session).isOk() || !remoteV4(session)) return 49;
    int result = configure(*session) ? 0 : 50;
    if (!result && frames) result = capture(*session, *cb);
    if (!session->close().isOk()) return 51;
    return result;
}
