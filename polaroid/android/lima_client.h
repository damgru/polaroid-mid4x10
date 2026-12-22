// MID4X10 has two separate DRM devices. Allocation stays on the display
// controller. Lima clients can import linear buffers but cannot modeset.
#pragma once

extern "C" const struct backend backend_rockchip;

static struct driver *mid4x10_driver(int fd)
{
    const char *prog = getprogname();
    if (!prog)
        return nullptr;
    const bool allocator = !strcmp(prog, "android.hardware.graphics.allocator-service.minigbm");
    const int node = drmGetNodeTypeFromFd(fd);
    if (node != (allocator ? DRM_NODE_PRIMARY : DRM_NODE_RENDER))
        return nullptr;

    drmVersionPtr version = drmGetVersion(fd);
    if (!version)
        return nullptr;
#ifdef MID4X10_TEST_VKMS_PAIR
    const char *expected = "vkms";
#elif defined(MID4X10_TEST_ROCKCHIP_VKMS)
    const char *expected = allocator ? "rockchip" : "vkms";
#else
    const char *expected = allocator ? "rockchip" : "lima";
#endif
    const bool matched = version->name && !strcmp(version->name, expected);
    drmFreeVersion(version);
    if (!matched)
        return nullptr;

    uint64_t prime = 0;
    const uint64_t required = allocator ? DRM_PRIME_CAP_EXPORT : DRM_PRIME_CAP_IMPORT;
    if (drmGetCap(fd, DRM_CAP_PRIME, &prime) || !(prime & required))
        return nullptr;

    // Both sides use the same linear formats. The caller replaces the
    // client's map/destroy callbacks and rejects allocation on that path.
    return drv_create(fd, &backend_rockchip);
}
