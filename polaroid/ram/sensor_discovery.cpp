// QEMU client for the platform registry and the unmodified board service.
#include <aidl/android/hardware/sensors/ISensors.h>
#include <android/binder_manager.h>
#include <unistd.h>

using namespace aidl::android::hardware::sensors;

int main() {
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
    return 0;
}
