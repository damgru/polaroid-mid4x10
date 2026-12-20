// Diskless QEMU only. Use handle zero and chained extensions as a two-service
// fixture, without installing a service manager or declaring a real HAL.
#include <android/binder_libbinder.h>
#include <binder/Binder.h>
#include <binder/IPCThreadState.h>
#include <binder/ProcessState.h>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>

extern "C" int hal_serve(int fd, int ready);
extern "C" int hal_remote(AIBinder *remote, int early);

extern "C" int publish_hal(AIBinder *keymint, AIBinder *shared, int ready)
{
    if (AIBinder_setExtension(keymint, shared) != STATUS_OK)
        return 0;
    // Send both AIDL objects through parcels so Binder propagates their stability.
    auto service = android::sp<android::BBinder>::make();
    service->setExtension(AIBinder_toPlatformBinder(keymint));
    auto ipc = android::IPCThreadState::self();
    ipc->setTheContextObject(service->localBinder());
    if (!android::ProcessState::self()->becomeContextManager() || write(ready, "1", 1) != 1)
        return 0;
    close(ready);
    ipc->joinThreadPool();
    return 0;
}

// Consumes fd. Only the server keeps access to the open TEE session device.
static int run_ipc(int fd, int early)
{
    int ready[2];
    if (symlink("/dev/binderfs/binder", "/dev/binder") || pipe(ready))
        return 0;
    pid_t child = fork();
    if (child < 0)
        return 0;
    if (!child) {
        close(ready[0]);
        hal_serve(fd, ready[1]);
        _exit(1);
    }
    close(ready[1]);
    char signal;
    int result = 0;
    if (!close(fd) && read(ready[0], &signal, 1) == 1 && signal == '1') {
        auto remote = android::ProcessState::self()->getContextObject(nullptr);
        if (remote && remote->remoteBinder())
            result = hal_remote(AIBinder_fromPlatformBinder(remote), early);
    }
    close(ready[0]);
    int status;
    return !kill(child, SIGKILL) && waitpid(child, &status, 0) == child &&
           WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL ? result : 0;
}

extern "C" int hal_ipc(int fd) { return run_ipc(fd, 0); }
extern "C" int verify_ended(int fd, int expected);
extern "C" int hal_early(int fd)
{
    if (!verify_ended(fd, 0)) {
        close(fd);
        return -2;
    }
    return run_ipc(fd, 1);
}
