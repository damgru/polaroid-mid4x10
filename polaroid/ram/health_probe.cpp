// QEMU only. AOSP Health and BatteryMonitor read the kernel's power_supply files.
#include <aidl/android/hardware/health/BnHealthInfoCallback.h>
#include <android/binder_process.h>
#include <android-base/unique_fd.h>
#include <android-base/file.h>
#include <android-base/properties.h>
#include <linux/bpf.h>
#include <property_info_serializer/property_info_serializer.h>
#include <poll.h>
#include <sys/mount.h>
#include <sys/system_properties.h>
#include <sys/timerfd.h>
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

    bool transition(BatteryStatus status, int level, bool ac, bool usb) {
        std::unique_lock guard(lock);
        return changed.wait_for(guard, std::chrono::seconds(8), [&] {
            return notifications && last.batteryStatus == status && last.batteryLevel == level
                   && last.chargerAcOnline == ac && last.chargerUsbOnline == usb;
        });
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

// QEMU-only equivalent of the prerequisites normally supplied by init and
// bpfloader. Set the readiness property only after pinning the AOSP filter.
static bool prepareLoop() {
    std::string filter;
    REQUIRE(android::base::ReadFileToString("/filter.bin", &filter));
    REQUIRE(!filter.empty() && filter.size() % sizeof(bpf_insn) == 0);
    REQUIRE(!mount("bpf", "/sys/fs/bpf", "bpf", MS_NODEV | MS_NOSUID | MS_NOEXEC, nullptr));
    REQUIRE(!mkdir("/sys/fs/bpf/vendor", 0755));
    union bpf_attr attr{};
    attr.prog_type = BPF_PROG_TYPE_SOCKET_FILTER;
    attr.insn_cnt = filter.size() / sizeof(bpf_insn);
    attr.insns = reinterpret_cast<uintptr_t>(filter.data());
    attr.license = reinterpret_cast<uintptr_t>("Apache 2.0");
    android::base::unique_fd prog(syscall(__NR_bpf, BPF_PROG_LOAD, &attr, sizeof(attr)));
    REQUIRE(prog >= 0);
    constexpr char path[] = "/sys/fs/bpf/vendor/prog_filterPowerSupplyEvents_skfilter_power_supply";
    attr = {};
    attr.bpf_fd = prog;
    attr.pathname = reinterpret_cast<uintptr_t>(path);
    REQUIRE(!syscall(__NR_bpf, BPF_OBJ_PIN, &attr, sizeof(attr)));
    REQUIRE(!chown(path, 0, 1000) && !chmod(path, 0440));

    std::string trie, error;
    REQUIRE(android::properties::BuildTrie({}, "u:object_r:default_prop:s0", "string", &trie, &error));
    REQUIRE(!mkdir(PROP_DIRNAME, 0711));
    REQUIRE(android::base::WriteStringToFile(trie, PROP_DIRNAME "/property_info"));
    REQUIRE(!chmod(PROP_DIRNAME "/property_info", 0444));
    // This minimal initramfs has no loaded SELinux policy for property xattrs.
    __system_property_area_init();
    constexpr char key[] = "bpf.progs_loaded";
    REQUIRE(!__system_property_add(key, sizeof(key) - 1, "1", 1));
    REQUIRE(android::base::GetProperty(key, "") == "1");
    return true;
}

// Observe the actual timer configured by unmodified HalHealthLoop.
class ObservedHealth final : public Health {
    int previous = 0;
  public:
    using Health::Health;
    int OnPrepareToWait() override {
        for (int fd = 0; fd < 64; ++fd) {
            itimerspec spec{};
            if (timerfd_gettime(fd, &spec) != 0 || !spec.it_interval.tv_sec) continue;
            if (previous != spec.it_interval.tv_sec) {
                previous = spec.it_interval.tv_sec;
                dprintf(1, "HealthLoop alarm %d seconds\n", previous);
            }
            break;
        }
        return -1;
    }
};

// Only the virtual PL031 is allowed to exercise suspend in this probe.
// The input and power test modules also require linux,dummy-virt.
static bool suspendGuest() {
    auto rtcInterrupts = [] {
        std::string text;
        if (!android::base::ReadFileToString("/proc/interrupts", &text)) return -1;
        auto pos = text.find("rtc-pl031");
        if (pos == std::string::npos) return -1;
        auto line = text.rfind('\n', pos);
        int irq, count;  // One CPU in this guest.
        if (line == std::string::npos || sscanf(text.c_str() + line + 1, "%d: %d", &irq, &count) != 2)
            return -1;
        return count;
    };
    int before = rtcInterrupts();
    REQUIRE(before >= 0);
    std::string successes;
    constexpr char stats[] = "/sys/power/suspend_stats/success";
    REQUIRE(android::base::ReadFileToString(stats, &successes) && successes == "0\n");
    android::base::unique_fd alarm(timerfd_create(CLOCK_BOOTTIME_ALARM, TFD_NONBLOCK));
    android::base::unique_fd state(open("/sys/power/state", O_WRONLY));
    REQUIRE(alarm >= 0 && state >= 0);
    itimerspec spec{};
    spec.it_value.tv_sec = 5;
    REQUIRE(!timerfd_settime(alarm, 0, &spec, nullptr));
    REQUIRE(write(state, "freeze", 6) == 6);

    REQUIRE(android::base::ReadFileToString(stats, &successes) && successes == "1\n");
    REQUIRE(rtcInterrupts() == before + 1);
    // The RTC interrupt can precede the precise timer by up to one second.
    pollfd event{alarm, POLLIN, 0};
    REQUIRE(poll(&event, 1, 2000) == 1 && (event.revents & POLLIN));
    uint64_t ticks;
    REQUIRE(read(alarm, &ticks, sizeof(ticks)) == sizeof(ticks) && ticks == 1);
    dprintf(1, "PL031 alarm IRQ and s2idle resume verified\n");
    return true;
}

static bool automatic() {
    ABinderProcess_startThreadPool();
    auto hal = remoteHal<IHealth>();
    int version = 0;
    REQUIRE(hal && hal->isRemote() && hal->getInterfaceVersion(&version).isOk() && version == 5);
    android::base::unique_fd log(open("/dev/kmsg", O_RDONLY | O_NONBLOCK));
    REQUIRE(log >= 0);
    char record[4096];
    bool attached = false;
    for (ssize_t n; (n = read(log, record, sizeof(record))) > 0;) {
        if (std::string_view(record, n).find("Successfully attached the BPF filter") != std::string_view::npos)
            attached = true;
    }
    REQUIRE(attached);
    dprintf(1, "HealthLoop BPF attached\n");
    auto observer = ndk::SharedRefBase::make<Observer>();
    REQUIRE(hal->registerCallback(observer).isOk());
    REQUIRE(observer->transition(BatteryStatus::CHARGING, 97, true, true));
    // No calls to update or getHealthInfo. The AXP192 driver polls every
    // five seconds. Even the shortest AOSP alarm interval is 60 seconds.
    REQUIRE(scenario("1") && observer->transition(BatteryStatus::DISCHARGING, 16, false, false));
    REQUIRE(suspendGuest());
    REQUIRE(scenario("2") && observer->transition(BatteryStatus::NOT_CHARGING, 97, false, true));
    REQUIRE(scenario("0") && observer->transition(BatteryStatus::CHARGING, 97, true, true));
    REQUIRE(hal->unregisterCallback(observer).isOk());
    dprintf(1, "HealthLoop automatic power_supply transitions verified\n");
    return true;
}

static void runLoop(std::shared_ptr<ObservedHealth> hal) {
    auto loop = std::make_shared<HalHealthLoop>(hal, hal);
    _exit(loop->StartLoop());
}

static bool loopTest() {
    REQUIRE(prepareLoop());
    android::base::unique_fd log(open("/dev/kmsg", O_WRONLY));
    REQUIRE(log >= 0 && !setenv("ANDROID_FILE__dev_kmsg", std::to_string(log.get()).c_str(), 1));
    return serve([] {
        auto config = std::make_unique<healthd_config>();
        android::hardware::health::InitHealthdConfig(config.get());
        return ndk::SharedRefBase::make<ObservedHealth>("default", std::move(config));
    }, automatic, runLoop, (1ULL << CAP_WAKE_ALARM) | (1ULL << CAP_BLOCK_SUSPEND));
}

extern "C" int health_ready() {
    if (!access("/filter.bin", F_OK)) return loopTest();
    return serve([] {
        auto config = std::make_unique<healthd_config>();
        android::hardware::health::InitHealthdConfig(config.get());
        return ndk::SharedRefBase::make<Health>("default", std::move(config));
    }, test);
}
