// Host fixture for the actual egl_display_t methods from the Android 17 checkout.
#include <algorithm>
#include <cassert>
#include <condition_variable>
#include <cstring>
#include <future>
#include <iterator>
#include <mutex>
#include <sstream>
#include <string>
#include <vector>

using EGLDisplay = void*;
using EGLBoolean = unsigned;
using EGLint = int;
enum { EGL_FALSE, EGL_TRUE, EGL_SUCCESS = 0x3000, EGL_NOT_INITIALIZED, EGL_BAD_ACCESS,
       EGL_VENDOR, EGL_VERSION, EGL_EXTENSIONS, EGL_CLIENT_APIS };
#define EGL_MAKE_VERSION(x, y, z) (10 * (x) + (y))
#define ALOGW(...) ((void)0)
#define ALOGE(...) ((void)0)
#define ALOGW_IF(c, ...) ((void)(c))
namespace android::base { bool GetBoolProperty(const char*, bool value) { return value; } }
namespace base = android::base;
namespace angle { void resetAnglePlatform(void*, void*) {} }
const char *sVendorString = "test", *sVersionString14 = "1.4", *sVersionString15 = "1.5";
const char *sClientApiString = "GLES", *gExtensionString = "EGL_test", *gBuiltinExtensionString = "";
int gHooksNoContext;
void setGLHooksThreadSpecific(int*) {}
thread_local int errorCode;
EGLBoolean setError(int e, EGLBoolean result) { errorCode = e; return result; }
std::promise<void> entered, resume;
int driverError = EGL_BAD_ACCESS;
int calls, queries, terminations, cacheStarts;
bool findExtension(const char* exts, const char*, size_t = 0) {
    assert(exts && !strcmp(exts, "valid"));
    return false;
}
struct egl_cache_t {
    static egl_cache_t* get() { static egl_cache_t instance; return &instance; }
    void initialize(void*) { ++cacheStarts; }
};
struct egl_connection_t {
    bool dso = true, angleLoaded = false;
    int major, minor, driverVersion;
    struct {
        bool eglCreateImage{}, eglDestroyImage{}, eglGetPlatformDisplay{};
        bool eglCreatePlatformWindowSurface{}, eglCreatePlatformPixmapSurface{};
        bool eglCreateSync{}, eglDestroySync{}, eglClientWaitSync{}, eglGetSyncAttrib{}, eglWaitSync{};
        bool eglInitialize(void*, int* major, int* minor) {
            if (++calls == 1) {
                entered.set_value();
                resume.get_future().wait();
                return false;
            }
            if (calls == 3) return false;
            *major = 1;
            *minor = 4;
            return true;
        }
        int eglGetError() { return driverError; }
        const char* eglQueryString(void*, int) { ++queries; return "valid"; }
        bool eglTerminate(void*) { ++terminations; return true; }
    } egl;
} gEGLImpl;

// Block the first driver call until both other callers have reached
// the condition variable. This checks wake-up without timing sleeps.
struct WaitPoint : std::condition_variable {
    std::promise<void> blocked;
    int waiters = 0;
    template<class Predicate>
    void wait(std::unique_lock<std::mutex>& guard, Predicate ready) {
        if (!ready() && ++waiters == 2) blocked.set_value();
        std::condition_variable::wait(guard, ready);
    }
};

struct egl_display_t {
    enum { NOT_INITIALIZED, INITIALIZED, TERMINATED };
    struct {
        void* dpy = nullptr;
        int state = NOT_INITIALIZED;
        struct { const char *vendor, *version, *extensions, *clientApi; }
            queryString = {nullptr, nullptr, "stale", nullptr};
    } disp;
    bool eglIsInitialized{}, hasColorSpaceSupport{}, finishOnSwap{}, traceGpuCompletion{};
    unsigned refs{};
    std::mutex refLock, lock;
    WaitPoint refCond;
    std::string mVendorString, mVersionString, mClientApiString, mExtensionString;
    struct Object { void destroy() {} };
    std::vector<Object*> objects;
    EGLBoolean initialize(int*, int*);
    EGLBoolean terminate();
};

#include "methods.inc"

int main() {
    egl_display_t display;
    auto first = std::async(std::launch::async, [&] {
        int major = 7, minor = 8;
        assert(!display.initialize(&major, &minor));
        assert(errorCode == EGL_BAD_ACCESS && major == 7 && minor == 8);
    });
    entered.get_future().wait();
    auto retry = [&] {
        int major, minor;
        assert(display.initialize(&major, &minor));
        assert(major == 1 && minor == 4);
    };
    auto second = std::async(std::launch::async, retry);
    auto third = std::async(std::launch::async, retry);
    display.refCond.blocked.get_future().wait();
    resume.set_value();
    first.get();
    second.get();
    third.get();
    assert(calls == 2 && display.refs == 2 && queries == 4 && cacheStarts == 1);
    assert(display.terminate() && terminations == 0);
    assert(display.terminate() && terminations == 1);
    driverError = EGL_SUCCESS;
    assert(!display.initialize(nullptr, nullptr) && errorCode == EGL_NOT_INITIALIZED);
    assert(!display.refs && !display.eglIsInitialized && !display.disp.queryString.extensions);
    assert(display.terminate() && terminations == 1);
    gEGLImpl.dso = false;
    assert(!display.initialize(nullptr, nullptr) && errorCode == EGL_NOT_INITIALIZED);
    assert(calls == 3 && queries == 4 && cacheStarts == 1);
    gEGLImpl.dso = true;
    retry();
    assert(display.terminate() && terminations == 2);
}
