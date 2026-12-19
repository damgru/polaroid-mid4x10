// QEMU client for the platform registry and the unmodified board service.
#include <aidl/android/hardware/sensors/ISensors.h>
#include <android/binder_manager.h>
#include <unistd.h>
#include <fmq/AidlMessageQueue.h>
#include <cmath>
#include "sensor_callback.h"

using namespace aidl::android::hardware::sensors;

static int stream(const std::shared_ptr<ISensors>& hal, int handle) {
    using aidl::android::hardware::common::fmq::SynchronizedReadWrite;
    using P = Event::EventPayload;
    android::AidlMessageQueue<Event, SynchronizedReadWrite> queue(32, true);
    android::AidlMessageQueue<int32_t, SynchronizedReadWrite> wake(8, true);
    if (!queue.isValid() || !wake.isValid()) return 45;
    auto cb = ndk::SharedRefBase::make<Callback>();
    if (!hal->initialize(queue.dupeDesc(), wake.dupeDesc(), cb).isOk()) return 46;
    if (!hal->batch(handle, 20000000, 0).isOk()) return 47;
    timespec ts{};
    clock_gettime(CLOCK_BOOTTIME, &ts);
    int64_t last = int64_t(ts.tv_sec) * 1000000000 + ts.tv_nsec;
    if (!hal->activate(handle, true).isOk()) return 48;
    for (int i = 0; i < 48; ++i) {
        Event e{};
        if (!queue.readBlocking(&e, 1, ISensors::EVENT_QUEUE_FLAG_BITS_EVENTS_READ,
                                ISensors::EVENT_QUEUE_FLAG_BITS_READ_AND_PROCESS, 2000000000)) return 49;
        if (e.sensorHandle != handle) return 50;
        if (i >= 10 && e.sensorType == SensorType::META_DATA &&
            e.payload.getTag() == P::Tag::meta && e.payload.get<P::Tag::meta>().what ==
            P::MetaData::MetaDataEventType::META_DATA_FLUSH_COMPLETE) {
            if (!hal->activate(handle, false).isOk() || hal->flush(handle).isOk()) return 51;
            return 0;
        }
        if (e.sensorType != SensorType::ACCELEROMETER || e.timestamp <= last ||
            e.payload.getTag() != P::Tag::vec3) return 52;
        last = e.timestamp;
        const auto& v = e.payload.get<P::Tag::vec3>();
        if (v.x != 0 || v.y != 0 || !(std::abs(v.z - 9.6936f) < 0.001f)) return 53;
        if (i == 9 && !hal->flush(handle).isOk()) return 54;
    }
    return 55;
}

int main(int argc, char** argv) {
    constexpr char name[] = "android.hardware.sensors.ISensors/default";
    if (getuid() != 2000 || !AServiceManager_isDeclared(name)) return 40;
    ndk::SpAIBinder binder;
    for (int i = 0; i < 80 && !binder.get(); ++i) {
        binder.set(AServiceManager_checkService(name));
        if (!binder.get()) usleep(50000);
    }
    if (!binder.get() || !AIBinder_isRemote(binder.get())) return 41;
    auto sensors = ISensors::fromBinder(binder);
    int32_t version = 0;
    if (!sensors || !sensors->getInterfaceVersion(&version).isOk() || version != 3) return 42;
    std::vector<SensorInfo> list;
    if (!sensors->getSensorsList(&list).isOk() || list.size() != 1) return 43;
    const auto& info = list.front();
    if (info.type != SensorType::ACCELEROMETER || info.name != "STK8312" ||
        info.vendor != "Sensortek" || info.sensorHandle != 1) return 44;
    if (argc == 1) return 0;
    if (argc != 2 || strcmp(argv[1], "--stream")) return 56;
    return stream(sensors, info.sensorHandle);
}
