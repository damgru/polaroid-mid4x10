// QEMU probe of the DRM atomic operations needed by Android's DRM composer.
#include <drm_fourcc.h>
#include <linux/sync_file.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "atomic failure: %s\n", #test); return 0; \
} } while (0)

static uint32_t property(int fd, uint32_t object, uint32_t type, const char *name, uint64_t *value)
{
    drmModeObjectPropertiesPtr props = drmModeObjectGetProperties(fd, object, type);
    CHECK(props);
    uint32_t id = 0;
    for (uint32_t i = 0; i < props->count_props; ++i) {
        drmModePropertyPtr prop = drmModeGetProperty(fd, props->props[i]);
        CHECK(prop);
        if (!strcmp(prop->name, name)) {
            id = prop->prop_id;
            if (value)
                *value = props->prop_values[i];
        }
        drmModeFreeProperty(prop);
        if (id)
            break;
    }
    drmModeFreeObjectProperties(props);
    return id;
}

static uint32_t primary(int fd)
{
    drmModePlaneResPtr planes = drmModeGetPlaneResources(fd);
    CHECK(planes);
    uint32_t id = 0;
    for (uint32_t i = 0; i < planes->count_planes; ++i) {
        uint64_t type;
        CHECK(property(fd, planes->planes[i], DRM_MODE_OBJECT_PLANE, "type", &type));
        if (type != DRM_PLANE_TYPE_PRIMARY)
            continue;
        drmModePlanePtr plane = drmModeGetPlane(fd, planes->planes[i]);
        // The VKMS guest has a single CRTC.
        CHECK(plane && (plane->possible_crtcs & 1));
        for (uint32_t f = 0; f < plane->count_formats; ++f)
            if (plane->formats[f] == DRM_FORMAT_ABGR8888)
                id = plane->plane_id;
        drmModeFreePlane(plane);
        if (id)
            break;
    }
    drmModeFreePlaneResources(planes);
    return id;
}

static int presented(int fence)
{
    struct pollfd wait = {.fd = fence, .events = POLLIN};
    CHECK(fence >= 0 && poll(&wait, 1, 2000) == 1 && (wait.revents & POLLIN));
    struct sync_file_info info = {0};
    CHECK(ioctl(fence, SYNC_IOC_FILE_INFO, &info) == 0 && info.status == 1);
    return 1;
}

int atomic_present(int fd, uint32_t crtc, uint32_t connector, uint32_t first, uint32_t second,
                   const struct drm_mode_modeinfo *mode)
{
    CHECK(drmSetClientCap(fd, DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1) == 0);
    CHECK(drmSetClientCap(fd, DRM_CLIENT_CAP_ATOMIC, 1) == 0);
    uint32_t plane = primary(fd);
    CHECK(plane);
    uint32_t blob;
    CHECK(drmModeCreatePropertyBlob(fd, mode, sizeof(*mode), &blob) == 0);
    drmModeAtomicReqPtr req = drmModeAtomicAlloc();
    CHECK(req);
#define SET(object, kind, key, val) do { \
    uint32_t id = property(fd, object, DRM_MODE_OBJECT_##kind, key, NULL); \
    CHECK(id && drmModeAtomicAddProperty(req, object, id, val) >= 0); \
} while (0)
    SET(connector, CONNECTOR, "CRTC_ID", crtc);
    SET(crtc, CRTC, "MODE_ID", blob);
    SET(crtc, CRTC, "ACTIVE", 1);
    SET(plane, PLANE, "CRTC_ID", crtc);
    SET(plane, PLANE, "FB_ID", first);
    SET(plane, PLANE, "CRTC_X", 0);
    SET(plane, PLANE, "CRTC_Y", 0);
    SET(plane, PLANE, "CRTC_W", mode->hdisplay);
    SET(plane, PLANE, "CRTC_H", mode->vdisplay);
    SET(plane, PLANE, "SRC_X", 0);
    SET(plane, PLANE, "SRC_Y", 0);
    SET(plane, PLANE, "SRC_H", (uint64_t)mode->vdisplay << 16);
    uint32_t flags = DRM_MODE_ATOMIC_ALLOW_MODESET;
    // A one-pixel source overrun must be rejected before the real commit.
    int cursor = drmModeAtomicGetCursor(req);
    SET(plane, PLANE, "SRC_W", (uint64_t)(mode->hdisplay + 1) << 16);
    CHECK(drmModeAtomicCommit(fd, req, flags | DRM_MODE_ATOMIC_TEST_ONLY, NULL) != 0);
    drmModeAtomicSetCursor(req, cursor);
    SET(plane, PLANE, "SRC_W", (uint64_t)mode->hdisplay << 16);
    CHECK(drmModeAtomicCommit(fd, req, flags | DRM_MODE_ATOMIC_TEST_ONLY, NULL) == 0);
    uint64_t active;
    CHECK(property(fd, plane, DRM_MODE_OBJECT_PLANE, "FB_ID", &active) && active == second);
    int fence = -1;
    SET(crtc, CRTC, "OUT_FENCE_PTR", (uintptr_t)&fence);
    CHECK(drmModeAtomicCommit(fd, req, flags, NULL) == 0 && presented(fence));
    CHECK(property(fd, plane, DRM_MODE_OBJECT_PLANE, "FB_ID", &active) && active == first);
    drmModeAtomicFree(req);
    CHECK(drmModeDestroyPropertyBlob(fd, blob) == 0);

    req = drmModeAtomicAlloc();
    CHECK(req);
    int next = -1;
    SET(plane, PLANE, "FB_ID", second);
    SET(plane, PLANE, "IN_FENCE_FD", fence);
    SET(crtc, CRTC, "OUT_FENCE_PTR", (uintptr_t)&next);
    CHECK(drmModeAtomicCommit(fd, req, DRM_MODE_ATOMIC_NONBLOCK, NULL) == 0);
    close(fence);
    CHECK(presented(next));
    close(next);
    CHECK(property(fd, plane, DRM_MODE_OBJECT_PLANE, "FB_ID", &active) && active == second);
    drmModeAtomicFree(req);
    dprintf(1, "DRM atomic test, modeset and fenced page flip verified\n");
    return 1;
}

// Capture the pixels composed by VKMS, not a copy of the input mapping.
// The caller keeps all framebuffer storage alive until both fences signal.
int atomic_camera(int fd, uint32_t crtc, uint32_t frame, uint32_t capture)
{
    CHECK(!drmSetClientCap(fd, DRM_CLIENT_CAP_WRITEBACK_CONNECTORS, 1));
    drmModeResPtr res = drmModeGetResources(fd);
    CHECK(res);
    uint32_t wb = 0;
    for (int i = 0; i < res->count_connectors; ++i) {
        drmModeConnectorPtr c = drmModeGetConnector(fd, res->connectors[i]);
        CHECK(c);
        if (c->connector_type == DRM_MODE_CONNECTOR_WRITEBACK)
            wb = c->connector_id;
        drmModeFreeConnector(c);
    }
    drmModeFreeResources(res);
    uint32_t plane = primary(fd);
    CHECK(wb && plane);
    int scanned = -1, written = -1;
    drmModeAtomicReqPtr req = drmModeAtomicAlloc();
    CHECK(req);
    SET(plane, PLANE, "FB_ID", frame);
    SET(crtc, CRTC, "OUT_FENCE_PTR", (uintptr_t)&scanned);
    SET(wb, CONNECTOR, "CRTC_ID", crtc);
    SET(wb, CONNECTOR, "WRITEBACK_FB_ID", capture);
    SET(wb, CONNECTOR, "WRITEBACK_OUT_FENCE_PTR", (uintptr_t)&written);
    CHECK(!drmModeAtomicCommit(fd, req, DRM_MODE_ATOMIC_ALLOW_MODESET, NULL));
    drmModeAtomicFree(req);
    CHECK(presented(scanned) && presented(written));
    close(scanned);
    close(written);
    uint64_t active;
    CHECK(property(fd, plane, DRM_MODE_OBJECT_PLANE, "FB_ID", &active) && active == frame);
    return 1;
}
