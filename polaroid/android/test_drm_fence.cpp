// Host fixture for the two real Android 17 fence waiters. No DRM hardware.
#include <cassert>
#include <cerrno>
#include <condition_variable>
#include <future>
#include <memory>
#include <mutex>
#include <optional>
#include <queue>
#include <string>
#include <thread>

#define ATRACE_NAME(...) ((void)0)
#define ALOGE(...) ((void)0)
#define ALOGI(...) ((void)0)
namespace base {
struct ScopedLockAssertion {
    explicit ScopedLockAssertion(std::mutex&) {}
};
}

using SharedFd = std::shared_ptr<int>;
static const auto main_thread = std::this_thread::get_id();
static std::promise<void> entered;
static std::promise<bool> release;
static bool signalled;
static thread_local bool waited;

// Force one initial wake on the unpatched worker. Wait until it has
// actually returned to sleep before checking the queue or stopping it.
struct WorkerCV : std::condition_variable {
    std::promise<void> idle;
    std::once_flag notified;

    void wait(std::unique_lock<std::mutex>& lock) {
        if (!waited) return;
        std::call_once(notified, [&] { idle.set_value(); });
        std::condition_variable::wait(lock);
    }
};

static int sync_wait(int fd, int timeout) {
    assert(fd == 12 && timeout == 500);
    if (std::this_thread::get_id() == main_thread) {
        if (signalled) return 0;
    } else {
        waited = true;
        entered.set_value();
        if (release.get_future().get()) return 0;
    }
    errno = ETIME;
    return -1;
}

struct DrmAtomicStateManager {
    std::mutex mutex_;
    WorkerCV cv_;
    bool exit_thread_ = false;
    int frames_staged_ = 1, frames_tracked_ = 0;
    SharedFd last_present_fence_ = std::make_shared<int>(12);
    std::queue<int> frame_objects_{{1, 2}};
    void WaitLastFrame();
    void StopThread();
    void ThreadFn();
    void CleanupPriorFrameResources();
    std::optional<int> submit() {
#include "submit.inc"
        return 1;
    }
    bool pending() {
        std::lock_guard lock(mutex_);
        return frames_tracked_ == 0 && last_present_fence_ && frame_objects_.size() == 2;
    }
};

#include "methods.inc"

int main(int argc, char** argv) {
    assert(argc == 2);
    const std::string mode(argv[1]);
    DrmAtomicStateManager manager;
    if (mode == "foreground") {
        manager.WaitLastFrame();
        if (!manager.pending()) return 10;  // Unpatched manager discarded frame 1.
        assert(!manager.submit() && manager.pending());
    } else {
        std::thread helper(&DrmAtomicStateManager::ThreadFn, &manager);
        entered.get_future().wait();
        if (mode == "stop") {
            manager.StopThread();
            release.set_value(false);
            helper.join();
            assert(manager.pending());
            return 0;
        }
        if (mode == "race") {
            signalled = true;
            manager.WaitLastFrame();
            release.set_value(true);
        } else {
            assert(mode == "helper");
            release.set_value(false);
        }
        manager.cv_.idle.get_future().wait();
        manager.StopThread();
        helper.join();
        if (mode == "helper" && !manager.pending()) return 10;
    }
    signalled = true;
    assert(manager.submit());
    assert(manager.frames_tracked_ == 1 && !manager.last_present_fence_);
    assert(manager.frame_objects_.size() == 1 && manager.frame_objects_.front() == 2);
}
