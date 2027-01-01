// Host fixture for the two real Android 17 fence waiters. No DRM hardware.
#include <cassert>
#include <cerrno>
#include <condition_variable>
#include <future>
#include <functional>
#include <memory>
#include <mutex>
#include <optional>
#include <queue>
#include <string>
#include <thread>

#define ATRACE_NAME(...) ((void)0)
#define ALOGE(message, ...) on_error(message)
#define ALOGW(...) ((void)0)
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
static bool signal_on_retry;
static int helper_waits;
static bool block_retry;
static std::promise<void> retry_started;
static std::promise<void> retry_done;
static int wait_error = ETIME;
static std::function<void()> late_signal;

static void on_error(const std::string& message) {
    if (late_signal && message.find("skipping atomic commit") != std::string::npos)
        late_signal();
}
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
        if (++helper_waits > 1) {
            assert(helper_waits == 2);
            if (block_retry) {
                retry_started.set_value();
                retry_done.get_future().wait();
                return 0;
            }
            if (signal_on_retry) return 0;
            errno = EINVAL;  // Permanent failure must not spin.
            return -1;
        }
        waited = true;
        entered.set_value();
        if (release.get_future().get()) return 0;
    }
    errno = wait_error;
    return -1;
}

struct AtomicCommitArgs {
    bool blocking = false;
    bool HasInputs() const { return true; }
};
using AtomicCommitResult = int;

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
    int WaitForPresent();
    std::optional<int> ExecuteAtomicCommit(AtomicCommitArgs&);
    int submits = 0, cleanups = 0;
    bool fail = false;
    void CleanFailedCommit() { ++cleanups; }
    std::optional<int> CommitFrame(AtomicCommitArgs& args, bool test_only) {
        assert(!test_only);
        ++submits;
        if (fail) return std::nullopt;
        if (args.blocking) {
            struct Request { int used_kms_objects; } request{3};
            auto* atomic_request = &request;
#include "blocking.inc"
        }
        return 1;
    }
    bool submit() {
        AtomicCommitArgs args;
        return ExecuteAtomicCommit(args).has_value();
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
    signal_on_retry = mode == "static";
    block_retry = mode == "retry-stop" || mode == "retry-race";
    if (mode == "broken") wait_error = EINVAL;
    if (mode == "missing") {
        manager.last_present_fence_.reset();
        manager.fail = true;
        assert(!manager.submit());
        if (manager.cleanups != 0) return 11;
        assert(manager.frames_tracked_ == 0 && manager.frame_objects_.size() == 2);
        manager.fail = false;
        assert(manager.submit() && manager.submits == 2);
        assert(manager.frames_tracked_ == 1 && !manager.last_present_fence_);
        assert(manager.frame_objects_.size() == 1 && manager.frame_objects_.front() == 3);
        manager.fail = true;
        assert(!manager.submit() && manager.cleanups == 1);
        return 0;
    }
    if (mode == "invalid") {
        wait_error = EINVAL;
        manager.fail = true;
        assert(!manager.submit() && manager.pending() && manager.cleanups == 0);
        manager.fail = false;
        assert(manager.submit() && manager.submits == 2);
        assert(manager.frames_tracked_ == 1 && !manager.last_present_fence_);
        assert(manager.frame_objects_.size() == 1 && manager.frame_objects_.front() == 3);
        return 0;
    }
    if (mode == "foreground") {
        manager.WaitLastFrame();
        if (!manager.pending()) return 10;  // Unpatched manager discarded frame 1.
        assert(!manager.submit() && manager.pending());
    } else {
        std::thread helper(&DrmAtomicStateManager::ThreadFn, &manager);
        entered.get_future().wait();
        if (block_retry) {
            release.set_value(false);
            retry_started.get_future().wait();
            assert(manager.pending());
            if (mode == "retry-stop") {
                manager.StopThread();
                retry_done.set_value();
                helper.join();
                assert(manager.pending());
            } else {
                signalled = true;
                manager.WaitLastFrame();
                retry_done.set_value();
                manager.cv_.idle.get_future().wait();
                manager.StopThread();
                helper.join();
                assert(manager.frames_tracked_ == 1 && !manager.last_present_fence_);
                assert(manager.frame_objects_.size() == 1 && manager.frame_objects_.front() == 2);
            }
            assert(helper_waits == 2);
            return 0;
        }
        if (mode == "stop") {
            manager.StopThread();
            release.set_value(false);
            helper.join();
            assert(manager.pending() && helper_waits == 1);
            return 0;
        }
        if (mode == "late") {
            auto idle = manager.cv_.idle.get_future();
            late_signal = [&] {
                release.set_value(true);
                idle.wait();
            };
            assert(!manager.submit());
            manager.StopThread();
            helper.join();
            assert(manager.cleanups == 0 && manager.submits == 0);
            assert(manager.frames_tracked_ == 1 && !manager.last_present_fence_);
            return 0;
        }
        if (mode == "race") {
            signalled = true;
            manager.WaitLastFrame();
            release.set_value(true);
        } else {
            assert(mode == "helper" || mode == "static" || mode == "broken");
            release.set_value(false);
        }
        manager.cv_.idle.get_future().wait();
        manager.StopThread();
        helper.join();
        if (mode == "static") {
            if (manager.pending()) return 12;
            assert(helper_waits == 2 && manager.submits == 0);
            assert(manager.frames_tracked_ == 1 && !manager.last_present_fence_);
            assert(manager.frame_objects_.size() == 1 && manager.frame_objects_.front() == 2);
            return 0;
        }
        if (mode == "broken") assert(helper_waits == 1 && manager.pending());
        if (mode == "helper" && !manager.pending()) return 10;
    }
    signalled = true;
    assert(manager.submit());
    assert(manager.frames_tracked_ == 1 && !manager.last_present_fence_);
    assert(manager.frame_objects_.size() == 1 && manager.frame_objects_.front() == 2);
}
