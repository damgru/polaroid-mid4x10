// QEMU fixture only. The remote AIDL service talks to a synthetic VHCI or H5 controller.
#include <aidl/android/hardware/bluetooth/BnBluetoothHciCallbacks.h>
#include <aidl/android/hardware/bluetooth/IBluetoothHci.h>
#include <android/binder_manager.h>
#include <android/binder_process.h>
#include <android/log.h>
#include <unistd.h>
#include <atomic>
#ifndef MID4X10_H5
#include <fcntl.h>
#include <thread>
#include <cstring>
#include <cstdio>
#endif
#include <cerrno>

using namespace aidl::android::hardware::bluetooth;
using ndk::ScopedAStatus;
using Packet = std::vector<uint8_t>;
#define LOG(...) __android_log_print(ANDROID_LOG_INFO, "MID4X10Hci", __VA_ARGS__)
#define CHECK(x)                                                                                   \
    do {                                                                                           \
        if (!(x)) {                                                                                \
            LOG("FAIL %s line %d errno=%d", #x, __LINE__, errno);                                  \
            _exit(1);                                                                              \
        }                                                                                          \
    } while (0)
#ifndef MID4X10_H5
#include "../vhci_peer.h"
#endif

static const Packet acl{1, 0x20, 8, 0, 4, 0, 0x40, 0, 0, 0x55, 0xaa, 0xff};
static const Packet reset{3, 0x0c, 0};
static const Packet complete{0x0e, 4, 1, 3, 0x0c, 0};

struct Callback final : BnBluetoothHciCallbacks {
    std::atomic<int> stage{0};
    ScopedAStatus initializationComplete(Status status) override
    {
        CHECK(status == Status::SUCCESS && stage == 0);
        stage = 1;
        return ScopedAStatus::ok();
    }
    ScopedAStatus hciEventReceived(const Packet &data) override
    {
        CHECK(stage == 1 && data == complete);
        stage = 2;
        return ScopedAStatus::ok();
    }
    ScopedAStatus aclDataReceived(const Packet &data) override
    {
        CHECK(stage == 2 && data == acl);
        stage = 3;
        return ScopedAStatus::ok();
    }
    ScopedAStatus scoDataReceived(const Packet &) override
    {
        _exit(2);
    }
    ScopedAStatus isoDataReceived(const Packet &) override
    {
        _exit(3);
    }
    void wait(int n)
    {
        for (int i = 0; stage < n && i < 300; ++i)
            usleep(100000);
        CHECK(stage == n);
    }
};
int main()
{
    CHECK(getuid() == 1002);
    alarm(180);
    ABinderProcess_startThreadPool();
    const char *name = "android.hardware.bluetooth.IBluetoothHci/default";
    CHECK(AServiceManager_isDeclared(name));
    ndk::SpAIBinder remote(AServiceManager_waitForService(name));
    CHECK(remote.get() && AIBinder_isRemote(remote.get()));
    auto hal = IBluetoothHci::fromBinder(remote);
    CHECK(hal);
    int32_t version = 0;
    std::string hash;
    CHECK(hal->getInterfaceVersion(&version).isOk() && version == IBluetoothHci::version);
    CHECK(hal->getInterfaceHash(&hash).isOk() && hash == IBluetoothHci::hash);
    LOG("AIDL remote service verified version=%d", version);
#ifndef MID4X10_H5
    int fd = open("/dev/vhci", O_RDWR | O_CLOEXEC);
    CHECK(fd >= 0);
    uint8_t create[] = {0xff, 0}, index[4];
    CHECK(write(fd, create, 2) == 2 && read(fd, index, 4) == 4);
    CHECK(index[0] == 0xff && !index[1] && !index[2] && !index[3]);
    LOG("VHCI controller 0 created");
    std::thread([fd] {
        while (respond(fd)) {
        }
        _exit(4);
    }).detach();
#endif
    auto cb = ndk::SharedRefBase::make<Callback>();
    CHECK(hal->initialize(cb).isOk());
    cb->wait(1);
    CHECK(hal->sendHciCommand(reset).isOk());
    cb->wait(2);
    CHECK(hal->sendAclData(acl).isOk());
    cb->wait(3);
    CHECK(hal->close().isOk());
#ifdef MID4X10_H5
    LOG("PASS remote AIDL HCI v1 reset and ACL echo via H5");
#else
    LOG("PASS remote AIDL HCI v1 reset and ACL echo via VHCI");
#endif
    _exit(0);
}
