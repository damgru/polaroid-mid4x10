// QEMU-only Binder context. No Android service manager is running in this guest.
#include "cros_gralloc/aidl/Allocator.h"
#include <aidlcommonsupport/NativeHandle.h>
#include <android/binder_libbinder.h>
#include <binder/Binder.h>
#include <binder/IPCThreadState.h>
#include <binder/ProcessState.h>
#include <hardware/gralloc.h>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>

using namespace aidl::android::hardware::graphics;
using android::ProcessState;
using android::IPCThreadState;

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "Binder allocator failure: %s\n", #test); return nullptr; \
} } while (0)

static native_handle_t *request(int width, int height, int usage, int *stride)
{
    auto remote = ProcessState::self()->getContextObject(nullptr);
    CHECK(remote && remote->remoteBinder());
    auto service = allocator::IAllocator::fromBinder(ndk::SpAIBinder(AIBinder_fromPlatformBinder(remote)));
    CHECK(service && service->isRemote());
    int32_t version = 0;
    CHECK(service->getInterfaceVersion(&version).isOk() && version == 3);
    std::string hash;
    CHECK(service->getInterfaceHash(&hash).isOk() && hash == allocator::IAllocator::hash);
    std::string suffix;
    CHECK(service->getIMapperLibrarySuffix(&suffix).isOk() && suffix == "minigbm");
    allocator::BufferDescriptorInfo desc;
    memcpy(desc.name.data(), "mid4x10", 8);
    desc.width = width;
    desc.height = height;
    desc.layerCount = 1;
    desc.format = common::PixelFormat::RGBA_8888;
    desc.usage = static_cast<common::BufferUsage>(usage);
    bool supported = false;
    CHECK(service->isSupported(desc, &supported).isOk() && supported);
    allocator::AllocationResult result;
    CHECK(service->allocate2(desc, 1, &result).isOk());
    CHECK(result.buffers.size() == 1 && result.stride >= width);
    *stride = result.stride;
    return android::dupFromAidl(result.buffers.front());
}

static void serve(int ready)
{
    auto service = ndk::SharedRefBase::make<allocator::impl::Allocator>();
    if (!service->init())
        _exit(2);
    auto binder = AIBinder_toPlatformBinder(service->asBinder().get());
    auto ipc = IPCThreadState::self();
    ipc->setTheContextObject(binder->localBinder());
    if (!ProcessState::self()->becomeContextManager() || write(ready, "1", 1) != 1)
        _exit(3);
    close(ready);
    ipc->joinThreadPool();
    _exit(4);
}

extern "C" native_handle_t *allocate_remote(int width, int height, int usage, int *stride)
{
    CHECK(symlink("/dev/binderfs/binder", "/dev/binder") == 0);
    int ready[2];
    CHECK(pipe(ready) == 0);
    pid_t child = fork();
    CHECK(child >= 0);
    if (!child) {
        close(ready[0]);
        serve(ready[1]);
    }
    close(ready[1]);
    char signal;
    bool started = read(ready[0], &signal, 1) == 1;
    close(ready[0]);
    native_handle_t *handle = started ? request(width, height, usage, stride) : nullptr;
    // Require that the handle survives the end of the service process.
    kill(child, SIGKILL);
    int status;
    CHECK(waitpid(child, &status, 0) == child && WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL);
    CHECK(handle);
    dprintf(1, "AIDL allocator V3 remote handle received after Binder transaction\n");
    return handle;
}
