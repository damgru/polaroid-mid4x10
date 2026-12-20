// SPDX-License-Identifier: Apache-2.0
#include <aidl/android/hardware/sensors/BnSensors.h>
#include <android/binder_manager.h>
#include <android/binder_process.h>
#include <fmq/AidlMessageQueue.h>

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <cstdint>
#include <deque>
#include <fcntl.h>
#include <mutex>
#include <poll.h>
#include <string_view>
#include <thread>
#include <unistd.h>

namespace mid4x10 {
using namespace aidl::android::hardware::sensors;
using aidl::android::hardware::common::fmq::MQDescriptor;
using aidl::android::hardware::common::fmq::SynchronizedReadWrite;
using android::base::unique_fd;
using Status = ndk::ScopedAStatus;
using Payload = Event::EventPayload;
template <typename T> using Queue = android::AidlMessageQueue<T, SynchronizedReadWrite>;

constexpr int kHandle = 1;
constexpr float kScale = 0.4616f;
constexpr int64_t kTick = 10000000;  // 100 Hz IIO hrtimer
struct Scan {
    int8_t x, y, z, pad[5];
    int64_t time;
};
static_assert(sizeof(Scan) == 16 && offsetof(Scan, time) == 8);

static bool matches(int dir, const char* attr, const char* expected) {
    unique_fd f(openat(dir, attr, O_RDONLY | O_CLOEXEC));
    char text[64];
    if (f < 0) return false;
    ssize_t n = TEMP_FAILURE_RETRY(read(f, text, sizeof(text)));
    return n > 0 && std::string_view(text, n) == expected;
}

static bool put(int dir, const char* attr, const char* value) {
    unique_fd f(openat(dir, attr, O_WRONLY | O_CLOEXEC));
    ssize_t n = strlen(value);
    return f >= 0 && TEMP_FAILURE_RETRY(write(f, value, n)) == n;
}

class Motion final : public BnSensors {
    std::mutex control;
    std::mutex io;
    unique_fd dir, stream;
    std::unique_ptr<Queue<Event>> events;
    std::unique_ptr<Queue<int32_t>> wake;
    using Flag = android::hardware::EventFlag;
    struct ReleaseFlag {
        void operator()(Flag* flag) const { Flag::deleteEventFlag(&flag); }
    };
    std::unique_ptr<Flag, ReleaseFlag> notification;
    struct Pending {
        Event event;
        uint64_t count;
    };
    std::deque<Pending> pending;
    std::atomic<bool> running{false};
    std::thread worker;
    int64_t period = kTick, next = 0;

    static Status invalid() { return Status::fromExceptionCode(EX_ILLEGAL_ARGUMENT); }
    static Status unsupported() { return Status::fromExceptionCode(EX_UNSUPPORTED_OPERATION); }
    static Status failure() { return Status::fromExceptionCode(EX_ILLEGAL_STATE); }

    bool configure() {
        for (int i = 0; i < 32; ++i) {
            std::string name = "iio:device" + std::to_string(i);
            dir.reset(open(("/sys/bus/iio/devices/" + name).c_str(), O_DIRECTORY | O_RDONLY | O_CLOEXEC));
            if (dir < 0 || !matches(dir, "name", "stk8312\n")) continue;
            stream.reset(open(("/dev/" + name).c_str(), O_RDONLY | O_NONBLOCK | O_CLOEXEC));
            if (stream < 0 || !put(dir, "buffer/enable", "0") ||
                !put(dir, "in_accel_sampling_frequency", "100") ||
                !matches(dir, "in_accel_scale", "0.461600\n") ||
                !put(dir, "current_timestamp_clock", "boottime") ||
                !put(dir, "trigger/current_trigger", "mid4x10") ||
                !matches(dir, "trigger/current_trigger", "mid4x10\n")) return false;
            for (const char* axis : {"in_accel_x_en", "in_accel_y_en", "in_accel_z_en", "in_timestamp_en"}) {
                if (!put(dir, ("scan_elements/" + std::string(axis)).c_str(), "1")) return false;
            }
            return put(dir, "buffer/length", "32") && put(dir, "buffer/enable", "1");
        }
        return false;
    }

    // Never wait for the framework while holding io. The next IIO poll
    // retries queued events, including flush completions, in FIFO order.
    void publish() {
        size_t space = events->availableToWrite();
        bool wrote = false;
        while (space && !pending.empty()) {
            auto& first = pending.front();
            if (!events->write(&first.event, 1)) break;
            if (--first.count == 0) pending.pop_front();
            --space;
            wrote = true;
        }
        if (wrote) notification->wake(EVENT_QUEUE_FLAG_BITS_READ_AND_PROCESS);
    }

    void queue(const Event& event) {
        if (pending.size() >= 64) {
            if (event.sensorType != SensorType::META_DATA) return;
            // Keep at most one extra slot for completions even during a
            // long stall. Consecutive markers still yield one event per flush.
            if (pending.back().event.sensorType == SensorType::META_DATA) {
                ++pending.back().count;
                return;
            }
        }
        pending.push_back({event, 1});
    }

    // One nonblocking read covers the entire 32-scan kernel buffer.
    bool drain() {
        publish();
        Scan samples[32];
        ssize_t bytes = TEMP_FAILURE_RETRY(read(stream, samples, sizeof(samples)));
        if (bytes < 0) return errno == EAGAIN;
        if (!bytes || bytes % sizeof(Scan)) return false;
        for (size_t i = 0; i < size_t(bytes) / sizeof(Scan); ++i) {
            auto& s = samples[i];
            if (s.time <= 0 || s.time + kTick / 2 < next) continue;
            // Rockchip vendor layout 6. Confirm in six physical orientations.
            Payload::Vec3 vector = {-s.y * kScale, -s.x * kScale, -s.z * kScale,
                                    SensorStatus::ACCURACY_LOW};
            Event event{};
            event.sensorHandle = kHandle;
            event.sensorType = SensorType::ACCELEROMETER;
            event.timestamp = s.time;
            event.payload.set<Payload::Tag::vec3>(vector);
            queue(event);
            if (!next || s.time > next + period) next = s.time;
            next += period;
        }
        publish();
        return true;
    }

    void run() {
        pollfd p{stream.get(), POLLIN, 0};
        while (running) {
            int n = TEMP_FAILURE_RETRY(poll(&p, 1, 50));
            std::lock_guard lock(io);
            if (!running) break;
            if (!n) {
                publish();
                continue;
            }
            if (n < 0 || !(p.revents & POLLIN) || !drain()) {
                running = false;
                put(dir, "buffer/enable", "0");
                break;
            }
        }
    }

    void stop() {
        running = false;
        if (worker.joinable()) worker.join();
        if (dir >= 0 && stream >= 0) put(dir, "buffer/enable", "0");
        pending.clear();
        stream.reset();
        dir.reset();
        next = 0;
    }

  public:
    ~Motion() override { stop(); }

    Status initialize(const MQDescriptor<Event, SynchronizedReadWrite>& eventDesc,
                      const MQDescriptor<int32_t, SynchronizedReadWrite>& wakeDesc,
                      const std::shared_ptr<ISensorsCallback>& callback) override {
        std::lock_guard lock(control);
        stop();
        notification.reset();
        events.reset();
        wake.reset();
        if (!callback) return invalid();
        auto e = std::make_unique<Queue<Event>>(eventDesc, true);
        auto w = std::make_unique<Queue<int32_t>>(wakeDesc, true);
        if (!e->isValid() || !w->isValid() || !e->getEventFlagWord()) return invalid();
        Flag* flag = nullptr;
        if (Flag::createEventFlag(e->getEventFlagWord(), &flag) != 0) return failure();
        notification.reset(flag);
        events = std::move(e);
        wake = std::move(w);  // Non-wakeup sensor, no wake lock handshake required.
        period = kTick;
        return Status::ok();
    }

    Status getSensorsList(std::vector<SensorInfo>* list) override {
        SensorInfo info{};
        info.sensorHandle = kHandle;
        info.name = "STK8312";
        info.vendor = "Sensortek";
        info.version = 1;
        info.type = SensorType::ACCELEROMETER;
        info.typeAsString = "android.sensor.accelerometer";
        // Negating the signed 8-bit IIO axes can produce +128 steps.
        info.maxRange = -INT8_MIN * kScale;
        info.resolution = kScale;
        info.minDelayUs = kTick / 1000;
        info.maxDelayUs = 1000000;
        info.flags = SensorInfo::SENSOR_FLAG_BITS_CONTINUOUS_MODE;
        *list = {info};
        return Status::ok();
    }

    Status activate(int32_t handle, bool enabled) override {
        if (handle != kHandle) return invalid();
        std::lock_guard lock(control);
        if (enabled && running) return Status::ok();
        stop();
        if (enabled) {
            if (!events || !configure()) {
                stop();
                return failure();
            }
            running = true;
            worker = std::thread(&Motion::run, this);
        }
        return Status::ok();
    }

    Status batch(int32_t handle, int64_t ns, int64_t latency) override {
        if (handle != kHandle || ns < 0 || latency < 0) return invalid();
        std::lock_guard lock(control);
        std::lock_guard data(io);
        period = std::clamp<int64_t>(ns, kTick, 1000000000);
        next = 0;
        return Status::ok();
    }

    Status flush(int32_t handle) override {
        std::lock_guard lock(control);
        std::lock_guard data(io);
        if (handle != kHandle || !running) return invalid();
        Event event{};
        event.sensorHandle = handle;
        event.sensorType = SensorType::META_DATA;
        event.payload.set<Payload::Tag::meta>(
            Payload::MetaData{Payload::MetaData::MetaDataEventType::META_DATA_FLUSH_COMPLETE});
        if (!drain()) return failure();
        queue(event);
        publish();
        return Status::ok();
    }

    Status setOperationMode(OperationMode mode) override {
        return mode == OperationMode::NORMAL ? Status::ok() : unsupported();
    }
    Status injectSensorData(const Event&) override { return Status::fromServiceSpecificError(ERROR_BAD_VALUE); }
    Status configDirectReport(int32_t, int32_t, RateLevel, int32_t*) override { return unsupported(); }
    Status registerDirectChannel(const SharedMemInfo&, int32_t*) override { return unsupported(); }
    Status unregisterDirectChannel(int32_t) override { return unsupported(); }
};

std::shared_ptr<ISensors> makeSensors() {
    return ndk::SharedRefBase::make<Motion>();
}
}  // namespace mid4x10

#ifndef MID4X10_SENSOR_TEST
int main() {
    ABinderProcess_setThreadPoolMaxThreadCount(0);
    auto service = mid4x10::makeSensors();
    std::string name = std::string(service->descriptor) + "/default";
    if (AServiceManager_addService(service->asBinder().get(), name.c_str()) != STATUS_OK) return 1;
    ABinderProcess_joinThreadPool();
    return 1;
}
#endif
