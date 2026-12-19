// QEMU only. AOSP Health and BatteryMonitor read the kernel's power_supply files.
#include <aidl/android/hardware/health/BnHealthInfoCallback.h>
#include <android/binder_process.h>
#include <android-base/unique_fd.h>
#include <chrono>
#include <condition_variable>
#include <fcntl.h>
#include <mutex>
#include <health-impl/Health.h>
#include <health/utils.h>

#define REQUIRE(test) do { if (!(test)) { \
    dprintf(1, "Health failure %d: %s\n", __LINE__, #test); return false; \
} } while (0)

#include "hal_guest.h"

using namespace aidl::android::hardware::health;

static bool scenario(const char* mode) {
    android::base::unique_fd fd(open("/sys/module/mid4x10_power_test/parameters/scenario", O_WRONLY));
    return fd >= 0 && write(fd, mode, 1) == 1;
}

// Android framework clients receive updates via oneway Binder calls.
class Observer final : public BnHealthInfoCallback {
    std::mutex lock;
    std::condition_variable changed;
    HealthInfo last;
    int notifications = 0;

  public:
    ndk::ScopedAStatus healthInfoChanged(const HealthInfo& next) override {
        std::lock_guard guard(lock);
        last = next;
        ++notifications;
        changed.notify_one();
        return ndk::ScopedAStatus::ok();
    }

    bool received(int count, BatteryStatus status, int level, bool ac, bool usb) {
        std::unique_lock guard(lock);
        return changed.wait_for(guard, std::chrono::seconds(2), [&] { return notifications >= count; })
               && notifications == count && last.batteryStatus == status && last.batteryLevel == level
               && last.chargerAcOnline == ac && last.chargerUsbOnline == usb;
    }
};

static bool test() {
    ABinderProcess_startThreadPool();
    auto hal = remoteHal<IHealth>();
    int version = 0;
    REQUIRE(hal && hal->isRemote() && hal->getInterfaceVersion(&version).isOk() && version == 5);
    HealthInfo info;
    for (int cycle = 0; cycle < 2; ++cycle) {
        REQUIRE(scenario("0") && hal->getHealthInfo(&info).isOk());
        REQUIRE(info.batteryPresent && info.batteryStatus == BatteryStatus::CHARGING);
        REQUIRE(info.chargerAcOnline && info.chargerUsbOnline && !info.chargerWirelessOnline);
        REQUIRE(info.batteryVoltageMillivolts == 4127 && info.batteryCurrentMicroamps == 434000);
        REQUIRE(info.batteryLevel == 97 && info.batteryTechnology == "Li-ion");
        int32_t value;
        REQUIRE(hal->getCapacity(&value).isOk() && value == 97);
        REQUIRE(hal->getCurrentNowMicroamps(&value).isOk() && value == 434000);
        REQUIRE(scenario("1") && hal->getHealthInfo(&info).isOk());
        REQUIRE(!info.chargerAcOnline && !info.chargerUsbOnline);
        REQUIRE(info.batteryStatus == BatteryStatus::DISCHARGING && info.batteryLevel == 16);
        REQUIRE(info.batteryVoltageMillivolts == 3696 && info.batteryCurrentMicroamps == -511500);
        REQUIRE(hal->getCurrentNowMicroamps(&value).isOk() && value == -511500);
        REQUIRE(scenario("5") && hal->getHealthInfo(&info).isOk());
        // Android 17 retains a recent level on a transient ADC fault.
        REQUIRE(info.batteryLevel == 16 && info.batteryVoltageMillivolts == 0);
        REQUIRE(scenario("2") && hal->getHealthInfo(&info).isOk());
        REQUIRE(info.batteryStatus == BatteryStatus::NOT_CHARGING);
        REQUIRE(!info.chargerAcOnline && info.chargerUsbOnline && info.batteryLevel == 97);
        REQUIRE(scenario("3") && hal->getHealthInfo(&info).isOk());
        REQUIRE(!info.batteryPresent && info.batteryLevel == 0);
        REQUIRE(scenario("4") && hal->getHealthInfo(&info).isOk());
        REQUIRE(info.batteryPresent && info.batteryLevel == 0 && !info.batteryCurrentMicroamps);
    }
    REQUIRE(scenario("0") && hal->getHealthInfo(&info).isOk() && info.batteryLevel == 97);
    auto observer = ndk::SharedRefBase::make<Observer>();
    REQUIRE(hal->registerCallback(observer).isOk());
    REQUIRE(observer->received(1, BatteryStatus::CHARGING, 97, true, true));
    REQUIRE(scenario("1") && hal->update().isOk());
    REQUIRE(observer->received(2, BatteryStatus::DISCHARGING, 16, false, false));
    REQUIRE(scenario("2") && hal->update().isOk());
    REQUIRE(observer->received(3, BatteryStatus::NOT_CHARGING, 97, false, true));
    REQUIRE(hal->unregisterCallback(observer).isOk());
    REQUIRE(hal->unregisterCallback(observer).getExceptionCode() == EX_ILLEGAL_ARGUMENT);
    REQUIRE(scenario("0") && hal->registerCallback(observer).isOk());
    REQUIRE(observer->received(4, BatteryStatus::CHARGING, 97, true, true));
    REQUIRE(hal->unregisterCallback(observer).isOk());
    dprintf(1, "Health AIDL V5 remote battery and charger transitions verified\n");
    return true;
}

extern "C" int health_ready() {
    return serve([] {
        auto config = std::make_unique<healthd_config>();
        android::hardware::health::InitHealthdConfig(config.get());
        return ndk::SharedRefBase::make<Health>("default", std::move(config));
    }, test);
}
