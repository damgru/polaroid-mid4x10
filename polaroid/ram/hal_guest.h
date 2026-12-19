// Isolated QEMU guest with one real Binder service per boot.
#pragma once
#include <android/binder_libbinder.h>
#include <binder/Binder.h>
#include <binder/IPCThreadState.h>
#include <binder/Parcel.h>
#include <binder/ProcessState.h>
#include <fakeservicemanager/FakeServiceManager.h>
#include <grp.h>
#include <signal.h>
#include <sys/stat.h>
#include <sys/prctl.h>
#include <linux/capability.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
using android::IPCThreadState;
using android::ProcessState;

// Binder handle zero is reserved for discovery. Run calls on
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

template <typename Interface>
static std::shared_ptr<Interface> remoteHal() {
    auto registry = ProcessState::self()->getContextObject(nullptr);
    android::Parcel request, reply;
    if (!registry || registry->transact(android::IBinder::FIRST_CALL_TRANSACTION, request, &reply) != android::OK) return nullptr;
    auto remote = reply.readStrongBinder();
    if (!remote || !remote->remoteBinder()) return nullptr;
    return Interface::fromBinder(ndk::SpAIBinder(AIBinder_fromPlatformBinder(remote)));
}

template <typename Factory>
static bool serve(Factory create, bool (*test)(),
                  void (*loop)(decltype(create())) = nullptr, uint64_t capabilities = 0) {
    // Match system/core/rootdir/init.rc before opening Binder as AID_SYSTEM.
    REQUIRE(!chmod("/dev/binderfs", 0755) && !chmod("/dev/binderfs/binder", 0666));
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
        if (capabilities && prctl(PR_SET_KEEPCAPS, 1L, 0L, 0L, 0L)) _exit(4);
        if (setgroups(0, nullptr) || setgid(1000) || setuid(1000) || getuid() != 1000) _exit(4);
        if (capabilities) {
            __user_cap_header_struct header = {_LINUX_CAPABILITY_VERSION_3, 0};
            __user_cap_data_struct caps[2] = {};
            for (int i = 0; i < 2; ++i)
                caps[i].effective = caps[i].permitted = capabilities >> (32 * i);
            if (syscall(__NR_capset, &header, caps)) _exit(5);
        }
        auto hal = create();
        auto binder = AIBinder_toPlatformBinder(hal->asBinder().get());
        auto ipc = IPCThreadState::self();
        auto registry = android::sp<Registry>::make(binder);
        ipc->setTheContextObject(registry);
        if (!ProcessState::self()->becomeContextManager() ||
            write(ready[1], "1", 1) != 1) _exit(2);
        close(ready[1]);
        if (loop) loop(hal);
        else ipc->joinThreadPool();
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
