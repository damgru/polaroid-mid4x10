// QEMU-only remote session checks for camera_provider_probe.cpp.
#pragma once
#include <aidl/android/hardware/camera/device/BnCameraDeviceCallback.h>
#include <aidl/android/hardware/camera/device/ICameraDeviceSession.h>
#include <fmq/AidlMessageQueue.h>

#include <hardware/gralloc.h>
#include <linux/videodev2.h>
#include <chrono>
#include <condition_variable>
#include <cstdlib>
#include <mutex>

constexpr int kPreviewFrames = 12;

using PreviewQueue = android::AidlMessageQueue<int8_t,
        aidl::android::hardware::common::fmq::SynchronizedReadWrite>;
constexpr int kFullQueueFrame = 5;

class SessionCallback final : public BnCameraDeviceCallback {
    std::mutex mutex;
    std::shared_ptr<PreviewQueue> metadataQueue;
    std::condition_variable changed;
    int32_t frame = -1, stream = -1;
    int64_t buffer = 0, timestamp = 0, previous = 0;
    bool complete = false, failed = false, errorNotified = false;
    int cancellations = 0;
    int jpegQuality = 0;
    size_t jpegBytes = 0;
    bool expectFence = false;
    std::vector<ndk::ScopedFileDescriptor> released;

    int32_t secondStream = -1;

    bool validBuffer(const StreamBuffer& out, int32_t expectedStream) {
        if (out.bufferId != buffer || out.streamId != expectedStream || !out.acquireFence.fds.empty() ||
            !out.acquireFence.ints.empty() || !out.releaseFence.ints.empty()) return false;
        if (expectFence) {
            if (out.releaseFence.fds.size() != 1) return false;
            // Keep a client-owned copy beyond the oneway callback's lifetime.
            int fd = dup(out.releaseFence.fds.front().get());
            if (fd < 0) return false;
            released.emplace_back(fd);
        } else if (!out.releaseFence.fds.empty()) {
            return false;
        }
        if (!out.buffer.fds.empty() || !out.buffer.ints.empty()) return false;
        return out.status == (cancellations ? BufferStatus::ERROR : BufferStatus::OK);
    }

    bool validResult(const CaptureResult& r) {
        const size_t count = secondStream < 0 ? 1 : 2;
        if (r.frameNumber != frame || r.outputBuffers.size() != count || !metadataQueue ||
            !validBuffer(r.outputBuffers[0], stream) ||
            (count == 2 && !validBuffer(r.outputBuffers[1], secondStream))) return false;
        if (cancellations) {
            return errorNotified && r.partialResult == 0 &&
                   r.fmqResultSize == 0 && r.result.metadata.empty() &&
                   r.physicalCameraMetadata.empty() && metadataQueue->availableToRead() == 0;
        }
        if (!timestamp || r.partialResult != 1 || r.fmqResultSize < 0) return false;
        CameraMetadata queued;
        if (r.fmqResultSize) {
            if (frame == kFullQueueFrame || !r.result.metadata.empty() ||
                r.fmqResultSize != static_cast<int64_t>(metadataQueue->availableToRead())) return false;
            queued.metadata.resize(r.fmqResultSize);
            if (!metadataQueue->read(reinterpret_cast<int8_t*>(queued.metadata.data()),
                                     queued.metadata.size())) return false;
        } else if (frame != kFullQueueFrame) {
            return false;
        }
        const auto& packet = r.fmqResultSize ? queued.metadata : r.result.metadata;
        auto m = reinterpret_cast<const camera_metadata_t*>(packet.data());
        size_t bytes = packet.size();
        camera_metadata_ro_entry_t e;
        if (bytes < calculate_camera_metadata_size(0, 0) ||
            validate_camera_metadata_structure(m, &bytes) || get_camera_metadata_size(m) != bytes ||
            find_camera_metadata_ro_entry(m, ANDROID_SENSOR_TIMESTAMP, &e) ||
            e.type != TYPE_INT64 || e.count != 1 || e.data.i64[0] != timestamp) return false;
        if (!jpegQuality) return true;
        if (find_camera_metadata_ro_entry(m, ANDROID_JPEG_QUALITY, &e) ||
            e.type != TYPE_BYTE || e.count != 1 || e.data.u8[0] != jpegQuality ||
            find_camera_metadata_ro_entry(m, ANDROID_JPEG_SIZE, &e) ||
            e.type != TYPE_INT32 || e.count != 1 || e.data.i32[0] < 4 ||
            e.data.i32[0] > MID_CAMERA_JPEG_CAPACITY - 8) return false;
        jpegBytes = e.data.i32[0];
        return true;
    }

    ScopedAStatus notify(const std::vector<NotifyMsg>& messages) override {
        std::lock_guard lock(mutex);
        if (complete || messages.size() != 1 || timestamp || errorNotified) {
            failed = true;
        } else if (cancellations && messages.front().getTag() == NotifyMsg::Tag::error) {
            const auto& error = messages.front().get<NotifyMsg::Tag::error>();
            errorNotified = error.frameNumber == frame && error.errorStreamId == -1 &&
                            error.errorCode == ErrorCode::ERROR_REQUEST;
            if (!errorNotified) failed = true;
        } else if (cancellations || messages.front().getTag() != NotifyMsg::Tag::shutter) {
            failed = true;
        } else {
            const auto& shutter = messages.front().get<NotifyMsg::Tag::shutter>();
            timestamp = shutter.timestamp;
            if (shutter.frameNumber != frame || timestamp <= previous) failed = true;
        }
        changed.notify_one();
        return ScopedAStatus::ok();
    }
    ScopedAStatus processCaptureResult(const std::vector<CaptureResult>& results) override {
        std::lock_guard lock(mutex);
        if (complete || results.size() != 1 || !validResult(results.front())) {
            failed = true;
        } else if (cancellations && --cancellations) {
            ++frame;
            ++buffer;
            errorNotified = false;
        } else {
            complete = true;
        }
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
    void expect(int32_t number, int32_t streamId, int64_t bufferId,
                const std::shared_ptr<PreviewQueue>& results, int cancelCount = 0,
                bool returnFence = false, int quality = 0, int32_t secondStreamId = -1) {
        std::lock_guard lock(mutex);
        jpegQuality = quality;
        jpegBytes = 0;
        expectFence = returnFence;
        released.clear();
        cancellations = cancelCount;
        errorNotified = false;
        metadataQueue = results;
        frame = number;
        stream = streamId;
        secondStream = secondStreamId;
        buffer = bufferId;
        complete = false;
        if (timestamp) previous = timestamp;
        timestamp = 0;
    }
    bool releaseStatus(size_t index, int status) {
        std::lock_guard lock(mutex);
        return index < released.size() && TestFence::status(released[index].get()) == status;
    }
    bool noCallbackWhilePending() {
        std::unique_lock lock(mutex);
        return !changed.wait_for(lock, std::chrono::milliseconds(50), [&] {
            return timestamp || complete || failed || errorNotified;
        });
    }
    bool waitForResult(size_t* size = nullptr) {
        std::unique_lock lock(mutex);
        if (!changed.wait_for(lock, std::chrono::seconds(5), [&] { return complete || failed; }) ||
            failed) return false;
        if (size) *size = jpegBytes;
        return true;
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

static bool check_capture(ICameraDeviceSession& session, SessionCallback& callback,
                          StreamConfiguration& config, PreviewQueue& queue,
                          const std::shared_ptr<PreviewQueue>& results) {
    auto& stream = config.streams.front().id;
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
    for (auto& handle : buffers.handles) {
        int stride = 0;
        REQUIRE(!buffers.allocator->alloc(buffers.allocator, 640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888,
                                          usage, &handle, &stride));
        REQUIRE(handle && stride >= 640 && handle->numFds >= 2 && handle->numInts > 0);
    }
    auto checkBuffer = [&](buffer_handle_t handle, int slot) {
        android_ycbcr view{};
        REQUIRE(!hal->lock_ycbcr(hal, handle, GRALLOC_USAGE_SW_READ_OFTEN, 0, 0, 640, 480, &view));
        bool valid = check_preview_pixels(view, slot);
        REQUIRE(!hal->unlock(hal, handle) && valid);
        return true;
    };
    for (int frame = 0; frame < kPreviewFrames; ++frame) {
        // Swap destinations after every pair so stale pixels fail validation.
        const int slot = frame % 2;
        const int index = slot ^ ((frame / 2) % 2);
        auto handle = buffers.handles[index];
        std::vector<CaptureRequest> batch(1);
        auto& req = batch.front();
        req.frameNumber = 1 + frame;
        req.inputBuffer.streamId = -1;
        auto& settings = req.settings.metadata;
        if (frame < 2) {
            REQUIRE(session.constructDefaultRequestSettings(RequestTemplate::PREVIEW, &req.settings).isOk());
            REQUIRE(!settings.empty());
            if (frame == 1) {
                REQUIRE(queue.write(reinterpret_cast<const int8_t*>(settings.data()), settings.size()));
                req.fmqSettingsSize = settings.size();
                settings.clear();
            }
        }
        auto& out = req.outputBuffers.emplace_back();
        out.streamId = stream;
        out.bufferId = 101 + index;
        auto invalid = [&](const std::vector<BufferCache>& removed = {}) {
            int32_t count = 0;
            return rejected(session.processCaptureRequest(batch, removed, &count),
                            camera::common::Status::ILLEGAL_ARGUMENT);
        };
        if (frame == 2) {
            out.bufferId = 999;
            REQUIRE(invalid());
            out.bufferId = 101 + index;
        }
        if (frame == 6) {
            // Eviction must take effect even if the request itself is invalid.
            BufferCache evict;
            evict.streamId = stream;
            evict.bufferId = out.bufferId;
            ++out.streamId;
            REQUIRE(invalid({evict}));
            out.streamId = stream;
            REQUIRE(invalid());
        }
        if (frame == 8 || frame == 10) {
            // A retained stream keeps its handles, but settings must be resent.
            if (frame == 10) out.streamId = ++stream;
            ++config.streamConfigCounter;
            std::vector<HalStream> streams;
            REQUIRE(session.configureStreams(config, &streams).isOk());
            REQUIRE(streams.size() == 1 && streams.front().id == stream);
            REQUIRE(invalid());
            REQUIRE(session.constructDefaultRequestSettings(RequestTemplate::PREVIEW, &req.settings).isOk());
            if (frame == 10) REQUIRE(invalid());
        }
        if (frame < 2 || frame == 6 || frame >= 10) {
            for (int i = 0; i < handle->numFds; ++i) {
                int fd = dup(handle->data[i]);
                REQUIRE(fd >= 0);
                out.buffer.fds.emplace_back(fd);
            }
            const int* ints = handle->data + handle->numFds;
            out.buffer.ints.assign(ints, ints + handle->numInts);
        }
        if (!frame) {
            ++out.streamId;
            REQUIRE(invalid());
            out.streamId = stream;
            auto saved = std::move(settings);
            settings.clear();
            REQUIRE(invalid());
            req.fmqSettingsSize = saved.size();
            REQUIRE(invalid());
            req.fmqSettingsSize = 0;
            settings = std::move(saved);
        }
        int32_t processed = 0;
        std::vector<int8_t> filler;
        if (req.frameNumber == kFullQueueFrame) {
            // No pending writes. Force the inline fallback without losing queued data.
            filler.assign(results->getQuantumCount(), 37);
            REQUIRE(results->write(filler.data(), filler.size()));
        }
        callback.expect(req.frameNumber, stream, out.bufferId, results);
        arm_frame();
        REQUIRE(session.processCaptureRequest(batch, {}, &processed).isOk() && processed == 1);
        REQUIRE(callback.waitForResult() && queue.availableToRead() == 0);
        if (!filler.empty()) {
            std::vector<int8_t> original(filler.size());
            REQUIRE(results->read(original.data(), original.size()) && original == filler);
        }
        REQUIRE(results->availableToRead() == 0);
        REQUIRE(checkBuffer(handle, slot));
    }
    dprintf(1, "GC0329 Binder preview inline and FMQ pixels verified\n");
    dprintf(1, "GC0329 AIDL result FMQ and inline fallback verified\n");
    dprintf(1, "GC0329 AIDL twelve cached preview frames verified\n");

    // Submit two cached outputs without triggering any sensor interrupts.
    std::vector<CaptureRequest> pair(2);
    for (int i = 0; i < 2; ++i) {
        pair[i].frameNumber = kPreviewFrames + 1 + i;
        pair[i].inputBuffer.streamId = -1;
        auto& dst = pair[i].outputBuffers.emplace_back();
        dst.streamId = stream;
        dst.bufferId = 101 + i;
    }
    const bool fences = std::getenv("MID_CAMERA_FENCES") != nullptr;
    std::unique_ptr<TestFence[]> pending;
    int32_t processed = 0;
    if (fences) {
        pending = std::make_unique<TestFence[]>(2);
        auto& acquire = pair[0].outputBuffers[0].acquireFence;
        auto invalid = [&] {
            return rejected(session.processCaptureRequest(pair, {}, &processed),
                            camera::common::Status::ILLEGAL_ARGUMENT);
        };
        acquire.fds.emplace_back(open("/sys/class/misc/mid_camera_fence/dev", O_RDONLY | O_CLOEXEC));
        REQUIRE(acquire.fds.front().get() >= 0 && invalid());
        acquire.fds.clear();
        for (int i = 0; i < 2; ++i) {
            auto& fd = acquire.fds.emplace_back(pending[i].exportFd());
            REQUIRE(fd.get() >= 0 && TestFence::status(fd.get()) == 0);
        }
        REQUIRE(invalid());
        acquire.fds.pop_back();
        acquire.ints.push_back(1);
        REQUIRE(invalid());
        acquire.ints.clear();
        auto& second = pair[1].outputBuffers[0].acquireFence;
        second.fds.emplace_back(pending[1].exportFd());
        REQUIRE(second.fds.front().get() >= 0 && TestFence::status(second.fds.front().get()) == 0);
    }
    callback.expect(pair[0].frameNumber, stream, 101, results, 2, fences);
    REQUIRE(session.processCaptureRequest(pair, {}, &processed).isOk() && processed == 2);
    auto start = std::chrono::steady_clock::now();
    REQUIRE(session.flush().isOk());
    auto elapsed = std::chrono::steady_clock::now() - start;
    dprintf(1, "GC0329 AIDL flush elapsed %lld us\n",
            (long long)std::chrono::duration_cast<std::chrono::microseconds>(elapsed).count());
    REQUIRE(elapsed < std::chrono::seconds(1));
    REQUIRE(callback.waitForResult() && !queue.availableToRead() && !results->availableToRead());

    if (fences) {
        for (auto& req : pair) req.outputBuffers[0].acquireFence.fds.clear();
        REQUIRE(callback.releaseStatus(0, 0) && callback.releaseStatus(1, 0));
        REQUIRE(pending[0].signal(true));
        REQUIRE(callback.releaseStatus(0, 1) && callback.releaseStatus(1, 0));
        REQUIRE(pending[1].signal(true) && callback.releaseStatus(1, 1));

        pending = std::make_unique<TestFence[]>(2);
        for (int i = 0; i < 2; ++i) {
            auto& fd = pair[i].outputBuffers[0].acquireFence.fds.emplace_back(pending[i].exportFd());
            REQUIRE(fd.get() >= 0 && TestFence::status(fd.get()) == 0);
        }
        REQUIRE(pending[1].signal(true));
    }

    // A successful submission must return before either frame is available.
    for (auto& req : pair) req.frameNumber += 2;
    callback.expect(pair[0].frameNumber, stream, 101, results);
    processed = 0;
    REQUIRE(session.processCaptureRequest(pair, {}, &processed).isOk() && processed == 2);
    for (int i = 0; i < 2; ++i) {
        if (i) callback.expect(pair[i].frameNumber, stream, 102, results);
        arm_frame();
        if (fences && i == 0) {
            REQUIRE(callback.noCallbackWhilePending());
            REQUIRE(pending[0].signal(true));
        }
        REQUIRE(callback.waitForResult() && !queue.availableToRead() && !results->availableToRead());
        REQUIRE(checkBuffer(buffers.handles[i], i));
    }
    dprintf(1, "GC0329 AIDL asynchronous batch and flush verified\n");

    int nextFrame = kPreviewFrames + 5;
    if (fences) {
        // A failed producer must return its error fence without touching the sensor.
        TestFence broken;
        pair.resize(1);
        auto& req = pair.front();
        req.frameNumber = nextFrame++;
        auto& fds = req.outputBuffers.front().acquireFence.fds;
        fds.clear();
        fds.emplace_back(broken.exportFd());
        REQUIRE(fds.front().get() >= 0 && broken.signal(false));
        REQUIRE(TestFence::status(fds.front().get()) == -EIO);
        callback.expect(req.frameNumber, stream, 101, results, 1, true);
        processed = 0;
        REQUIRE(session.processCaptureRequest(pair, {}, &processed).isOk() && processed == 1);
        fds.clear();
        REQUIRE(callback.waitForResult() && callback.releaseStatus(0, -EIO));
        REQUIRE(!queue.availableToRead() && !results->availableToRead());
        dprintf(1, "GC0329 AIDL fence wait and cancellation verified\n");
    }

    // Separate Binder transactions may be in flight together. Keep the
    // sensor idle so neither can finish before the explicit close.
    REQUIRE(session.flush().isOk());
    callback.expect(nextFrame, stream, 101, results, 2);
    for (int i = 0; i < 2; ++i) {
        std::vector<CaptureRequest> single(1);
        auto& request = single.front();
        request.frameNumber = nextFrame + i;
        request.inputBuffer.streamId = -1;
        auto& out = request.outputBuffers.emplace_back();
        out.streamId = stream;
        out.bufferId = 101 + i;
        processed = 0;
        REQUIRE(session.processCaptureRequest(single, {}, &processed).isOk() && processed == 1);
        if (!i) {
            ++request.frameNumber;
            REQUIRE(rejected(session.processCaptureRequest(single, {}, &processed),
                             camera::common::Status::ILLEGAL_ARGUMENT));
        }
    }
    REQUIRE(session.close().isOk());
    REQUIRE(callback.waitForResult() && !results->availableToRead());
    dprintf(1, "GC0329 AIDL close with two outstanding requests verified\n");
    return true;
}

static bool check_stills(ICameraDeviceSession& session, SessionCallback& callback,
                         StreamConfiguration config) {
    auto preview = config.streams.front();
    preview.usage = aidl::android::hardware::graphics::common::BufferUsage::CPU_READ_OFTEN;
    ++preview.id;
    auto& blob = config.streams.front();
    blob.format = aidl::android::hardware::graphics::common::PixelFormat::BLOB;
    blob.dataSpace = aidl::android::hardware::graphics::common::Dataspace::JFIF;
    blob.usage = aidl::android::hardware::graphics::common::BufferUsage::CPU_READ_OFTEN;
    blob.bufferSize = MID_CAMERA_JPEG_CAPACITY;
    ++config.streamConfigCounter;
    std::vector<HalStream> streams;
    REQUIRE(session.configureStreams(config, &streams).isOk() && streams.size() == 1);
    aidl::android::hardware::common::fmq::MQDescriptor<int8_t,
            aidl::android::hardware::common::fmq::SynchronizedReadWrite> desc;
    REQUIRE(session.getCaptureResultMetadataQueue(&desc).isOk());
    auto results = std::make_shared<PreviewQueue>(desc, false);
    REQUIRE(results->isValid());
    const hw_module_t* module = nullptr;
    REQUIRE(!hw_get_module(GRALLOC_HARDWARE_MODULE_ID, &module) && module);
    auto hal = reinterpret_cast<const gralloc_module_t*>(module);
    struct Buffer {
        alloc_device_t* allocator = nullptr;
        buffer_handle_t handle = nullptr, yuv = nullptr;
        ~Buffer() {
            if (yuv) allocator->free(allocator, yuv);
            if (handle) allocator->free(allocator, handle);
            if (allocator) gralloc_close(allocator);
        }
    } buffer;
    REQUIRE(!gralloc_open(module, &buffer.allocator) && buffer.allocator && hal->lock);
    constexpr int usage = GRALLOC_USAGE_HW_CAMERA_WRITE | GRALLOC_USAGE_SW_WRITE_OFTEN |
                          GRALLOC_USAGE_SW_READ_OFTEN;
    int stride = 0;
    REQUIRE(!buffer.allocator->alloc(buffer.allocator, MID_CAMERA_JPEG_CAPACITY, 1, HAL_PIXEL_FORMAT_BLOB,
                                     usage, &buffer.handle, &stride));
    auto h = buffer.handle;
    REQUIRE(h && h->numFds >= 1 && h->numInts > 0);
    const int32_t jpegId = blob.id;
    auto attach = [](StreamBuffer& dst, buffer_handle_t handle) {
        for (int j = 0; j < handle->numFds; ++j) {
            int fd = dup(handle->data[j]);
            REQUIRE(fd >= 0);
            dst.buffer.fds.emplace_back(fd);
        }
        const int* ints = handle->data + handle->numFds;
        dst.buffer.ints.assign(ints, ints + handle->numInts);
        return true;
    };
    for (int i = 0; i < 4; ++i) {
        const bool paired = i >= 2;
        const int quality = i % 2 ? 70 : 90;
        if (i == 2) {
            dprintf(1, "GC0329 Binder JPEG cached BLOB and two qualities verified\n");
            config.streams.push_back(preview);
            ++config.streamConfigCounter;
            REQUIRE(session.configureStreams(config, &streams).isOk() && streams.size() == 2);
            REQUIRE(streams[0].id == jpegId && streams[1].id == preview.id && hal->lock_ycbcr);
            REQUIRE(!buffer.allocator->alloc(buffer.allocator, 640, 480, HAL_PIXEL_FORMAT_YCbCr_420_888,
                                             usage | GRALLOC_USAGE_HW_TEXTURE, &buffer.yuv, &stride));
            REQUIRE(buffer.yuv && stride >= 640 && buffer.yuv->numFds >= 2 && buffer.yuv->numInts > 0);
        }
        std::vector<CaptureRequest> batch(1);
        auto& req = batch.front();
        req.frameNumber = i + 1;
        req.inputBuffer.streamId = -1;
        REQUIRE(session.constructDefaultRequestSettings(RequestTemplate::STILL_CAPTURE, &req.settings).isOk());
        auto m = reinterpret_cast<camera_metadata_t*>(req.settings.metadata.data());
        camera_metadata_entry_t entry;
        REQUIRE(!find_camera_metadata_entry(m, ANDROID_JPEG_QUALITY, &entry) &&
                entry.type == TYPE_BYTE && entry.count == 1);
        entry.data.u8[0] = quality;
        // A retained JPEG stream keeps its handle across reconfiguration.
        // Reuse the same buffer number in the second stream, then reverse
        // request order with both handles omitted to exercise the cache.
        auto& dst = req.outputBuffers.emplace_back();
        dst.streamId = jpegId;
        dst.bufferId = 101;
        if (!i) REQUIRE(attach(dst, h));
        if (paired) {
            auto& yuv = req.outputBuffers.emplace_back();
            yuv.streamId = preview.id;
            yuv.bufferId = 101;
            if (i == 2) REQUIRE(attach(yuv, buffer.yuv));
            std::swap(req.outputBuffers[0], req.outputBuffers[1]);
            auto& second = req.outputBuffers[1];
            auto invalid = [&] {
                // AIDL sends no return count on a service exception.
                int32_t processed = 0;
                return rejected(session.processCaptureRequest(batch, {}, &processed),
                                camera::common::Status::ILLEGAL_ARGUMENT);
            };
            // The first import must roll back if the next target is
            // invalid. Retrying with a handle would otherwise collide
            // with a stale entry from the rejected request.
            second.bufferId = 999;
            REQUIRE(invalid());
            second.streamId = preview.id;
            second.bufferId = 101;
            REQUIRE(invalid());
            second.streamId = jpegId;
            if (i == 2) std::swap(req.outputBuffers[0], req.outputBuffers[1]);
        }
        callback.expect(req.frameNumber, req.outputBuffers[0].streamId, 101, results, 0, false, quality,
                        paired ? req.outputBuffers[1].streamId : -1);
        arm_frame();
        int32_t count = 0;
        REQUIRE(session.processCaptureRequest(batch, {}, &count).isOk() && count == 1);
        size_t bytes = 0;
        REQUIRE(callback.waitForResult(&bytes) && !results->availableToRead());
        void* ptr = nullptr;
        REQUIRE(!hal->lock(hal, h, GRALLOC_USAGE_SW_READ_OFTEN, 0, 0, MID_CAMERA_JPEG_CAPACITY, 1, &ptr));
        bool valid = check_binder_jpeg(static_cast<const uint8_t*>(ptr), MID_CAMERA_JPEG_CAPACITY, bytes, quality);
        if (paired) {
            android_ycbcr view{};
            bool locked = !hal->lock_ycbcr(hal, buffer.yuv, GRALLOC_USAGE_SW_READ_OFTEN, 0, 0, 640, 480, &view);
            valid = valid && locked && check_preview_pixels(view, i % 2) &&
                    matches_binder_preview(static_cast<const uint8_t*>(ptr), bytes, quality,
                                           static_cast<const uint8_t*>(view.y), view.ystride,
                                           static_cast<const uint8_t*>(view.cb), view.cstride);
            if (locked && hal->unlock(hal, buffer.yuv)) valid = false;
        }
        REQUIRE(!hal->unlock(hal, h) && valid);
        dprintf(1, "GC0329 JPEG quality=%d bytes=%zu\n", quality, bytes);
    }
    dprintf(1, "GC0329 Binder paired YUV and JPEG pixels and cache verified\n");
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
    Queue request(requests, false);
    auto resultQueue = std::make_shared<Queue>(results, false);
    auto& result = *resultQueue;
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
    auto idle = config;
    auto& fake = idle.streams.front();
    fake.id = 42;
    fake.width = 320;
    fake.height = 240;
    fake.format = PixelFormat::IMPLEMENTATION_DEFINED;
    fake.usage = static_cast<BufferUsage>(GRALLOC_USAGE_HW_COMPOSER);
    REQUIRE(supports(idle, false));
    REQUIRE(rejected(first->configureStreams(idle, &streams), Status::ILLEGAL_ARGUMENT));
    REQUIRE(supports(config, true));
    REQUIRE(first->configureStreams(config, &streams).isOk() && negotiated(streams));
    fake.usage = BufferUsage::CPU_READ_OFTEN;
    REQUIRE(rejected(first->configureStreams(idle, &streams), Status::ILLEGAL_ARGUMENT));
    fake.usage = static_cast<BufferUsage>(GRALLOC_USAGE_HW_COMPOSER);
    idle.streamConfigCounter = ++config.streamConfigCounter;
    REQUIRE(first->configureStreams(idle, &streams).isOk() && streams.size() == 1);
    REQUIRE(streams[0].id == fake.id && streams[0].overrideFormat == fake.format &&
            streams[0].maxBuffers == 1);
    REQUIRE(rejected(first->configureStreams(idle, &streams), Status::ILLEGAL_ARGUMENT));
    // Camera3 can send a serialized empty parameter set, with the read
    // usage requested by ImageReader instead of a texture consumer.
    auto reader = config;
    auto& params = reader.sessionParams.metadata;
    auto* empty = allocate_camera_metadata(0, 0);
    REQUIRE(empty);
    params.resize(get_camera_metadata_size(empty));
    memcpy(params.data(), empty, params.size());
    free_camera_metadata(empty);
    reader.streams[0].usage = BufferUsage::CPU_READ_OFTEN;
    reader.streamConfigCounter = ++config.streamConfigCounter;
    REQUIRE(supports(reader, true));
    REQUIRE(first->configureStreams(reader, &streams).isOk() && streams.size() == 1);
    REQUIRE(static_cast<int64_t>(streams[0].producerUsage) ==
            (GRALLOC_USAGE_SW_WRITE_OFTEN | GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_HW_CAMERA_WRITE));
    auto jpeg = reader;
    auto& blob = jpeg.streams.front();
    blob.format = PixelFormat::BLOB;
    blob.dataSpace = aidl::android::hardware::graphics::common::Dataspace::JFIF;
    blob.bufferSize = MID_CAMERA_JPEG_CAPACITY;
    jpeg.streamConfigCounter = ++config.streamConfigCounter;
    for (auto query : {reader, jpeg}) {
        auto& candidate = query.streams.front();
        candidate.id = -1;
        candidate.bufferSize = 0;
        REQUIRE(supports(query, true));
        REQUIRE(rejected(first->configureStreams(query, &streams), Status::ILLEGAL_ARGUMENT));
        ConfigureStreamsRet invalid;
        REQUIRE(rejected(first->configureStreamsV2(query, &invalid), Status::ILLEGAL_ARGUMENT));
        candidate.id = -2;
        REQUIRE(supports(query, false));
        candidate.id = -1;
        candidate.bufferSize = MID_CAMERA_JPEG_CAPACITY;
        REQUIRE(supports(query, false));
        candidate.bufferSize = 0;
        candidate.usage = BufferUsage::PROTECTED;
        REQUIRE(supports(query, false));
    }
    REQUIRE(supports(jpeg, true));
    REQUIRE(first->configureStreams(jpeg, &streams).isOk() && streams.size() == 1);
    REQUIRE(streams[0].overrideFormat == PixelFormat::BLOB &&
            streams[0].overrideDataSpace == blob.dataSpace &&
            static_cast<int64_t>(streams[0].producerUsage) ==
                (GRALLOC_USAGE_SW_WRITE_OFTEN | GRALLOC_USAGE_HW_CAMERA_WRITE));
    auto paired = reader;
    paired.streams.push_back(blob);
    REQUIRE(supports(paired, false));  // duplicate assigned stream ID
    REQUIRE(rejected(first->configureStreams(paired, &streams), Status::ILLEGAL_ARGUMENT));
    ++paired.streams[1].id;
    REQUIRE(supports(paired, true));
    paired.streamConfigCounter = ++config.streamConfigCounter;
    REQUIRE(first->configureStreams(paired, &streams).isOk() && streams.size() == 2);
    for (size_t i = 0; i < 2; ++i) {
        REQUIRE(streams[i].id == paired.streams[i].id && streams[i].maxBuffers == 2 &&
                streams[i].overrideFormat == paired.streams[i].format &&
                streams[i].overrideDataSpace == paired.streams[i].dataSpace);
    }
    auto queryPair = paired;
    for (auto& s : queryPair.streams) {
        s.id = -1;
        s.bufferSize = 0;
    }
    REQUIRE(supports(queryPair, true));
    REQUIRE(rejected(first->configureStreams(queryPair, &streams), Status::ILLEGAL_ARGUMENT));
    paired.streams[0] = blob;
    REQUIRE(supports(paired, false));  // two JPEG outputs
    REQUIRE(rejected(first->configureStreams(paired, &streams), Status::ILLEGAL_ARGUMENT));
    --blob.bufferSize;
    REQUIRE(supports(jpeg, false));
    ++blob.bufferSize;
    blob.dataSpace = aidl::android::hardware::graphics::common::Dataspace::UNKNOWN;
    REQUIRE(supports(jpeg, false));
    params.pop_back();
    REQUIRE(!params.empty() && supports(reader, false));
    REQUIRE(first->constructDefaultRequestSettings(RequestTemplate::PREVIEW, &reader.sessionParams).isOk());
    REQUIRE(supports(reader, false));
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
    if (capture) {
        REQUIRE(check_capture(*first, *callback, config, request, resultQueue));
    } else {
        REQUIRE(first->flush().isOk());
    }
    REQUIRE(first->close().isOk());
    REQUIRE(rejected(first->flush(), Status::INTERNAL_ERROR));
    REQUIRE(rejected(first->configureStreams(config, &streams), Status::INTERNAL_ERROR));
    REQUIRE(rejected(first->configureStreamsV2(config, &reply), Status::INTERNAL_ERROR));
    {
        // A separate file must see an allocated queue still owned by the HAL.
        android::base::unique_fd observer(open("/dev/video0", O_RDWR | O_NONBLOCK | O_CLOEXEC));
        REQUIRE(observer.ok());
        v4l2_requestbuffers release{};
        release.memory = V4L2_MEMORY_MMAP;
        release.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
        REQUIRE(ioctl(observer.get(), VIDIOC_REQBUFS, &release) < 0 && errno == EBUSY);
    }
    REQUIRE(device->open(callback, &second).isOk() && second && second->isRemote());
    REQUIRE(rejected(first->flush(), Status::INTERNAL_ERROR));
    config.streamConfigCounter = 0;
    REQUIRE(second->configureStreams(config, &streams).isOk() && negotiated(streams));
    output.id = 31;
    output.format = PixelFormat::YCBCR_420_888;
    ++config.streamConfigCounter;
    REQUIRE(second->configureStreamsV2(config, &reply).isOk() && negotiated(reply.halStreams));
    if (capture && std::getenv("MID_CAMERA_JPEG"))
        REQUIRE(check_stills(*second, *callback, config));
    REQUIRE(second->flush().isOk() && second->close().isOk());
    dprintf(1, "GC0329 V4L2 queue held across Binder session reopen verified\n");
    // Drop the last remote handle without close(). Binder may deliver
    // the release asynchronously. Only CAMERA_IN_USE is transient.
    REQUIRE(device->open(callback, &first).isOk() && first && first->isRemote());
    for (int round = 0; round < 8; ++round) {
        config.streamConfigCounter = 0;
        REQUIRE(first->configureStreams(config, &streams).isOk() && negotiated(streams));
        first.reset();
        for (int attempt = 0; attempt < 200; ++attempt) {
            auto status = device->open(callback, &first);
            if (status.isOk()) break;
            REQUIRE(rejected(status, Status::CAMERA_IN_USE) && !first);
            usleep(2000);
        }
        REQUIRE(first && first->isRemote());
    }
    REQUIRE(first->close().isOk());
    dprintf(1, "GC0329 Binder session release without close verified x8\n");
    return true;
}
