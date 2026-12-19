// QEMU-only Binder context. The client owns both FMQs in a separate process.
#include <aidl/android/hardware/sensors/BnSensorsCallback.h>
#include <aidl/android/hardware/sensors/ISensors.h>
#include <android/binder_libbinder.h>
#include <binder/Binder.h>
#include <binder/IPCThreadState.h>
#include <binder/Parcel.h>
#include <binder/ProcessState.h>
#include <fmq/AidlMessageQueue.h>
#include <fakeservicemanager/FakeServiceManager.h>
#include <cmath>
#include <grp.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

using namespace aidl::android::hardware::sensors;
using aidl::android::hardware::common::fmq::SynchronizedReadWrite;
using android::IPCThreadState;
using android::ProcessState;
namespace mid4x10 { std::shared_ptr<ISensors> makeSensors(); }

#define REQUIRE(test) do { if (!(test)) { \
    dprintf(1, "Sensor failure %d: %s\n", __LINE__, #test); return false; \
} } while (0)

struct Callback final : BnSensorsCallback {
    ndk::ScopedAStatus onDynamicSensorsConnected(const std::vector<SensorInfo>&) override {
        return ndk::ScopedAStatus::ok();
    }
    ndk::ScopedAStatus onDynamicSensorsDisconnected(const std::vector<int32_t>&) override {
        return ndk::ScopedAStatus::ok();
    }
};

// This guest has no property service to select memfd in libcutils. Supply
// real shared memory to the FMQ descriptor constructor on the client side.
template <typename T>
static auto descriptor(int count) {
    aidl::android::hardware::common::fmq::MQDescriptor<T, SynchronizedReadWrite> desc;
    desc.quantum = sizeof(T);
    desc.flags = android::hardware::kSynchronizedReadWrite;
    int bytes = count * desc.quantum;
    desc.grantors = {{0, 0, 8}, {0, 8, 8}, {0, 16, bytes}, {0, 16 + bytes, 4}};
    desc.handle.fds.emplace_back(memfd_create("sensor-fmq", MFD_CLOEXEC | MFD_ALLOW_SEALING));
    int fd = desc.handle.fds[0].get();
    if (fd < 0 || ftruncate(fd, 20 + bytes) ||
        fcntl(fd, F_ADD_SEALS, F_SEAL_GROW | F_SEAL_SHRINK)) _exit(12);
    return desc;
}

// Binder handle zero is reserved for discovery. Send queue FDs only to
// the normal service object returned by this isolated guest registry.
class Registry final : public android::BBinder {
    android::sp<android::IBinder> service;
  public:
    explicit Registry(android::sp<android::IBinder> target) : service(std::move(target)) {}
    android::status_t onTransact(uint32_t code, const android::Parcel&, android::Parcel* reply,
                                 uint32_t) override {
        if (code != FIRST_CALL_TRANSACTION || !reply) return android::UNKNOWN_TRANSACTION;
        return reply->writeStrongBinder(service);
    }
};

static int64_t nowMs() {
    timespec ts{};
    clock_gettime(CLOCK_BOOTTIME, &ts);
    return int64_t(ts.tv_sec) * 1000 + ts.tv_nsec / 1000000;
}

// A foreground client may pause while a flush, disable or reconnect arrives.
static bool stress(const std::shared_ptr<ISensors>& hal, int h, const std::shared_ptr<Callback>& cb) {
    using P = Event::EventPayload;
    for (int cycle = 0; cycle < 12; ++cycle) {
        android::AidlMessageQueue<Event, SynchronizedReadWrite> queue(descriptor<Event>(4));
        android::AidlMessageQueue<int32_t, SynchronizedReadWrite> wake(descriptor<int32_t>(4));
        REQUIRE(hal->initialize(queue.dupeDesc(), wake.dupeDesc(), cb).isOk());
        REQUIRE(hal->batch(h, 10000000, 0).isOk() && hal->activate(h, true).isOk());
        for (int i = 0; i < 200 && queue.availableToWrite(); ++i) usleep(5000);
        REQUIRE(!queue.availableToWrite());
        // The last three cycles also fill the HAL's 64-entry pending buffer.
        usleep(cycle < 9 ? 250000 : 850000);
        int64_t start = nowMs();
        dprintf(1, "Sensor stalled cycle %d full\n", cycle);
        if (cycle % 3 == 0) {
            REQUIRE(hal->activate(h, false).isOk());
        } else if (cycle % 3 == 1) {
            for (int i = 0; i < 3; ++i) REQUIRE(hal->flush(h).isOk());
        } else {
            android::AidlMessageQueue<Event, SynchronizedReadWrite> next(descriptor<Event>(8));
            REQUIRE(hal->initialize(next.dupeDesc(), wake.dupeDesc(), cb).isOk());
            REQUIRE(!hal->flush(h).isOk() && next.availableToRead() == 0);
        }
        auto elapsed = nowMs() - start;
        dprintf(1, "Sensor stalled command %d: %lld ms\n", cycle, static_cast<long long>(elapsed));
        REQUIRE(elapsed < 500);
        Event event{};
        if (cycle % 3 == 1) {
            int markers = 0;
            int samples = 0;
            for (int i = 0; i < 96 && markers != 3; ++i) {
                REQUIRE(queue.readBlocking(&event, 1, ISensors::EVENT_QUEUE_FLAG_BITS_EVENTS_READ,
                                           ISensors::EVENT_QUEUE_FLAG_BITS_READ_AND_PROCESS, 1000000000));
                if (event.sensorType == SensorType::META_DATA) {
                    REQUIRE(event.payload.getTag() == P::Tag::meta &&
                            event.payload.get<P::Tag::meta>().what ==
                            P::MetaData::MetaDataEventType::META_DATA_FLUSH_COMPLETE);
                    ++markers;
                } else {
                    REQUIRE(event.sensorType == SensorType::ACCELEROMETER);
                    ++samples;
                }
            }
            REQUIRE(markers == 3 && samples >= 4);
            if (cycle == 10) REQUIRE(samples == 68);
            // Returning from flush must not leave the producer stopped.
            REQUIRE(queue.readBlocking(&event, 1, ISensors::EVENT_QUEUE_FLAG_BITS_EVENTS_READ,
                                       ISensors::EVENT_QUEUE_FLAG_BITS_READ_AND_PROCESS, 1000000000));
            REQUIRE(event.sensorType == SensorType::ACCELEROMETER);
            REQUIRE(hal->activate(h, false).isOk());
        }
        REQUIRE(!hal->flush(h).isOk());
        while (queue.read(&event, 1)) {}
        usleep(40000);
        REQUIRE(!queue.availableToRead() && !wake.availableToRead());
        if (cycle % 3 == 0) {
            // Reuse the descriptor without initialize. No previous epoch may leak.
            int64_t epoch = nowMs() * 1000000;
            REQUIRE(hal->activate(h, true).isOk());
            REQUIRE(queue.readBlocking(&event, 1, ISensors::EVENT_QUEUE_FLAG_BITS_EVENTS_READ,
                                       ISensors::EVENT_QUEUE_FLAG_BITS_READ_AND_PROCESS, 1000000000));
            REQUIRE(event.sensorType == SensorType::ACCELEROMETER && event.timestamp >= epoch);
            REQUIRE(hal->activate(h, false).isOk());
        }
    }
    dprintf(1, "Sensor FMQ stalled reader passed 12 lifecycle cycles\n");
    return true;
}

static bool test() {
    auto registry = ProcessState::self()->getContextObject(nullptr);
    android::Parcel request, reply;
    REQUIRE(registry && registry->transact(android::IBinder::FIRST_CALL_TRANSACTION, request, &reply) == android::OK);
    auto remote = reply.readStrongBinder();
    REQUIRE(remote && remote->remoteBinder());
    auto hal = ISensors::fromBinder(ndk::SpAIBinder(AIBinder_fromPlatformBinder(remote)));
    int version = 0;
    REQUIRE(hal && hal->isRemote() && hal->getInterfaceVersion(&version).isOk() && version == 3);
    std::vector<SensorInfo> list;
    REQUIRE(hal->getSensorsList(&list).isOk() && list.size() == 1);
    REQUIRE(list[0].name == "STK8312" && list[0].type == SensorType::ACCELEROMETER);
    int h = list[0].sensorHandle;
    auto cb = ndk::SharedRefBase::make<Callback>();
    for (int period : {20000000, 40000000}) {
        android::AidlMessageQueue<Event, SynchronizedReadWrite> events(descriptor<Event>(64));
        android::AidlMessageQueue<int32_t, SynchronizedReadWrite> wake(descriptor<int32_t>(8));
        REQUIRE(events.isValid() && wake.isValid());
        REQUIRE(hal->initialize(events.dupeDesc(), wake.dupeDesc(), cb).isOk());
        REQUIRE(!hal->activate(h + 1, true).isOk() && !hal->flush(h).isOk());
        REQUIRE(hal->batch(h, period, 0).isOk());
        REQUIRE(hal->activate(h, true).isOk());
        Event event{};
        auto readEvent = [&] {
            return events.readBlocking(&event, 1, ISensors::EVENT_QUEUE_FLAG_BITS_EVENTS_READ,
                                      ISensors::EVENT_QUEUE_FLAG_BITS_READ_AND_PROCESS, 2000000000);
        };
        int64_t first = 0, last = 0;
        for (int i = 0; i < 10; ++i) {
            REQUIRE(readEvent());
            REQUIRE(event.sensorHandle == h && event.sensorType == SensorType::ACCELEROMETER);
            REQUIRE(event.timestamp > last);
            if (!i) first = event.timestamp;
            last = event.timestamp;
            using P = Event::EventPayload;
            REQUIRE(event.payload.getTag() == P::Tag::vec3);
            auto vec = event.payload.get<P::Tag::vec3>();
            REQUIRE(fabsf(fabsf(vec.x) - 5 * 0.4616f) < 0.0001f);
            REQUIRE(fabsf(vec.y - 3 * 0.4616f) < 0.0001f);
            REQUIRE(fabsf(vec.z + 21 * 0.4616f) < 0.0001f);
        }
        REQUIRE(last - first >= 8LL * period && last - first < 15LL * period);
        if (period == 20000000) {
            for (char pose = '1'; pose <= '6'; ++pose) {
                int fd = open("/sys/module/mid4x10_input_test/parameters/pose", O_WRONLY);
                REQUIRE(fd >= 0 && write(fd, &pose, 1) == 1);
                close(fd);
                for (int i = 0; i < 24; ++i) {
                    REQUIRE(readEvent() && event.sensorHandle == h && event.timestamp > last);
                    last = event.timestamp;
                    using P = Event::EventPayload;
                    REQUIRE(event.payload.getTag() == P::Tag::vec3);
                    auto vec = event.payload.get<P::Tag::vec3>();
                    if (i >= 4) {
                        dprintf(1, "POSE %c %lld %.6f %.6f %.6f\n", pose,
                                static_cast<long long>(last), vec.x, vec.y, vec.z);
                    }
                }
            }
            int fd = open("/sys/module/mid4x10_input_test/parameters/pose", O_WRONLY);
            REQUIRE(fd >= 0 && write(fd, "0", 1) == 1);
            close(fd);
        }
        dprintf(1, "Requesting FMQ flush\n");
        REQUIRE(hal->flush(h).isOk());
        dprintf(1, "FMQ flush accepted\n");
        int count = 0;
        do {
            REQUIRE(++count <= 64 && readEvent());
        } while (event.sensorType == SensorType::ACCELEROMETER);
        REQUIRE(event.sensorType == SensorType::META_DATA && event.sensorHandle == h);
        using P = Event::EventPayload;
        REQUIRE(event.payload.getTag() == P::Tag::meta &&
                event.payload.get<P::Tag::meta>().what == P::MetaData::MetaDataEventType::META_DATA_FLUSH_COMPLETE);
        dprintf(1, "Stopping accelerometer\n");
        REQUIRE(hal->activate(h, false).isOk());
        REQUIRE(wake.availableToRead() == 0);
        dprintf(1, "Sensor AIDL V3 FMQ verified at %d ms\n", period / 1000000);
    }
    return stress(hal, h, cb);
}

extern "C" int sensor_ready() {
    REQUIRE(!mkdir("/config/iio/triggers/hrtimer/mid4x10", 0700));
    // ueventd applies the same attributes to the physical I2C device.
    REQUIRE(!chown("/dev/iio:device0", 1000, 1000) && !chmod("/dev/iio:device0", 0400));
    for (const char* attr : {SENSOR_ATTRS}) {
        auto path = std::string("/sys/bus/iio/devices/iio:device0/") + attr;
        REQUIRE(!chown(path.c_str(), 1000, 1000) && !chmod(path.c_str(), 0600));
    }
    REQUIRE(!symlink("/dev/binderfs/binder", "/dev/binder"));
    int ready[2];
    REQUIRE(pipe(ready) == 0);
    pid_t pid = fork();
    REQUIRE(pid >= 0);
    // libbinder occasionally looks up binder_stats_consumer. This minimal
    // guest never starts the property service or sets servicemanager.ready.
    // Use AOSP's local test registry for incidental service lookups only.
    // The tested HAL is still remote and reached via the kernel context object.
    android::setDefaultServiceManager(android::sp<android::FakeServiceManager>::make());
    REQUIRE(!android::defaultServiceManager()->checkService(android::String16("binder_stats_consumer")));
    if (!pid) {
        close(ready[0]);
        auto hal = mid4x10::makeSensors();
        auto binder = AIBinder_toPlatformBinder(hal->asBinder().get());
        auto ipc = IPCThreadState::self();
        auto registry = android::sp<Registry>::make(binder);
        ipc->setTheContextObject(registry);
        if (!ProcessState::self()->becomeContextManager() ||
            setgroups(0, nullptr) || setgid(1000) || setuid(1000) || getuid() != 1000 || write(ready[1], "1", 1) != 1) _exit(2);
        close(ready[1]);
        ipc->joinThreadPool();
        _exit(3);
    }
    close(ready[1]);
    char signal;
    bool ok = read(ready[0], &signal, 1) == 1 && test();
    close(ready[0]);
    kill(pid, SIGKILL);
    int status;
    REQUIRE(waitpid(pid, &status, 0) == pid && WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL);
    return ok;
}
