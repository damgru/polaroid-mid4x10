// Exercise the exact minigbm selection helper with simulated DRM identities.
#include <cassert>
#include <cstdint>
#include <cstring>

struct backend {};
extern "C" const backend backend_rockchip = {};
struct driver {} instance;
struct Version { const char *name; } version;
using drmVersionPtr = Version*;
enum { DRM_NODE_PRIMARY = 0, DRM_NODE_RENDER = 2, DRM_CAP_PRIME = 5,
       DRM_PRIME_CAP_IMPORT = 1, DRM_PRIME_CAP_EXPORT = 2 };

static int node, cap_error, allocated, versions;
static const char *process;
static uint64_t capabilities;

static const char *getprogname() { return process; }
static int drmGetNodeTypeFromFd(int) { return node; }
static drmVersionPtr drmGetVersion(int) {
    ++versions;
    return &version;
}
static void drmFreeVersion(drmVersionPtr ptr) {
    assert(ptr == &version);
    --versions;
}
static int drmGetCap(int, uint64_t cap, uint64_t *value) {
    assert(cap == DRM_CAP_PRIME);
    *value = capabilities;
    return cap_error;
}
static driver *drv_create(int fd, const backend *ops) {
    assert(fd == 7 && ops == &backend_rockchip);
    ++allocated;
    return &instance;
}

#include "lima_client.h"

int main() {
    const char *names[] = {"rockchip", "lima", "vkms", "other", nullptr};
    const char *programs[] = {"android.hardware.graphics.allocator-service.minigbm",
                              "com.android.launcher3", "surfaceflinger", nullptr};
    for (auto program : programs)
        for (auto name : names)
            for (node = -1; node <= 2; ++node)
                for (capabilities = 0; capabilities < 4; ++capabilities)
                    for (cap_error = -1; cap_error <= 0; ++cap_error) {
                        process = program;
                        version.name = name;
                        allocated = 0;
                        bool allocator = program == programs[0];
                        bool valid = program && name && !cap_error &&
                            (allocator ? node == 0 && !strcmp(name, "rockchip") && (capabilities & 2)
                                       : node == 2 && !strcmp(name, "lima") && (capabilities & 1));
                        assert(mid4x10_driver(7) == (valid ? &instance : nullptr));
                        assert(allocated == int(valid) && versions == 0);
                    }
}
