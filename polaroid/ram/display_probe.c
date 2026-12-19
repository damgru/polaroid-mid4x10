// QEMU-only KMS exerciser linked against the Android product's Bionic.
#include <drm/drm.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#define CHECK(test) do { if (!(test)) { \
    static const char msg[] = "KMS failure: " #test "\n"; \
    write(1, msg, sizeof(msg) - 1); return 0; \
} } while (0)

// Pixel clock and sync edges are generated from the compiled panel node.
static const struct drm_mode_modeinfo panel = {
    .clock = PANEL_CLOCK_KHZ,
    .hdisplay = PANEL_WIDTH, .hsync_start = PANEL_HSTART, .hsync_end = PANEL_HEND, .htotal = PANEL_HTOTAL,
    .vdisplay = PANEL_HEIGHT, .vsync_start = PANEL_VSTART, .vsync_end = PANEL_VEND, .vtotal = PANEL_VTOTAL,
    .flags = DRM_MODE_FLAG_NHSYNC | DRM_MODE_FLAG_NVSYNC,
    .type = DRM_MODE_TYPE_USERDEF, .name = "1024x600"
};

static int load(const char *path)
{
    int fd = open(path, O_RDONLY);
    CHECK(fd >= 0);
    int rc = syscall(__NR_finit_module, fd, "", 0);
    close(fd);
    if (rc) write(1, path, __builtin_strlen(path));
    return rc == 0;
}

static int framebuffer(int fd, uint32_t color, uint32_t *id)
{
    struct drm_mode_create_dumb buf = {.width = PANEL_WIDTH, .height = PANEL_HEIGHT, .bpp = 32};
    CHECK(ioctl(fd, DRM_IOCTL_MODE_CREATE_DUMB, &buf) == 0);
    CHECK(buf.pitch == PANEL_WIDTH * 4 && buf.size == buf.pitch * PANEL_HEIGHT);
    struct drm_mode_map_dumb map = {.handle = buf.handle};
    CHECK(ioctl(fd, DRM_IOCTL_MODE_MAP_DUMB, &map) == 0);
    volatile uint32_t *pixels = mmap64(NULL, buf.size, PROT_READ | PROT_WRITE,
                                       MAP_SHARED, fd, map.offset);
    CHECK(pixels != MAP_FAILED);
    for (unsigned i = 0; i < PANEL_WIDTH * PANEL_HEIGHT; ++i)
        pixels[i] = color;
    CHECK(pixels[PANEL_WIDTH * PANEL_HEIGHT - 1] == color);
    CHECK(munmap((void *)pixels, buf.size) == 0);
    struct drm_mode_fb_cmd fb = {
        .width = PANEL_WIDTH, .height = PANEL_HEIGHT, .pitch = buf.pitch,
        .bpp = 32, .depth = 24, .handle = buf.handle
    };
    CHECK(ioctl(fd, DRM_IOCTL_MODE_ADDFB, &fb) == 0);
    *id = fb.fb_id;
    return 1;
}

int display_ready(void)
{
    CHECK(load("/drm_shmem_helper.ko") && load("/vkms.ko"));
    CHECK(mknod("/dev/card0", S_IFCHR | 0600, makedev(226, 0)) == 0);
    int fd = open("/dev/card0", O_RDWR);
    CHECK(fd >= 0);
    uint32_t crtc, connector;
    struct drm_mode_card_res res = {
        .count_crtcs = 1, .crtc_id_ptr = (uintptr_t)&crtc,
        .count_connectors = 1, .connector_id_ptr = (uintptr_t)&connector
    };
    CHECK(ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, &res) == 0);
    CHECK(res.count_crtcs == 1 && res.count_connectors == 1);
    uint32_t first, second;
    CHECK(framebuffer(fd, 0xff0000, &first) && framebuffer(fd, 0x00ff00, &second));
    struct drm_mode_crtc state = {
        .set_connectors_ptr = (uintptr_t)&connector, .count_connectors = 1,
        .crtc_id = crtc, .fb_id = first, .mode_valid = 1, .mode = panel
    };
    CHECK(ioctl(fd, DRM_IOCTL_MODE_SETCRTC, &state) == 0);
    struct drm_mode_crtc_page_flip flip = {
        .crtc_id = crtc, .fb_id = second, .flags = DRM_MODE_PAGE_FLIP_EVENT,
        .user_data = 0x123456789ULL
    };
    CHECK(ioctl(fd, DRM_IOCTL_MODE_PAGE_FLIP, &flip) == 0);
    struct pollfd wait = {.fd = fd, .events = POLLIN};
    CHECK(poll(&wait, 1, 2000) == 1 && (wait.revents & POLLIN));
    struct drm_event_vblank event;
    CHECK(read(fd, &event, sizeof(event)) == sizeof(event));
    CHECK(event.base.type == DRM_EVENT_FLIP_COMPLETE && event.user_data == flip.user_data);
    struct drm_mode_crtc result = {.crtc_id = crtc};
    CHECK(ioctl(fd, DRM_IOCTL_MODE_GETCRTC, &result) == 0);
    CHECK(result.mode_valid && result.fb_id == second && result.mode.clock == PANEL_CLOCK_KHZ);
    CHECK(result.mode.hdisplay == PANEL_WIDTH && result.mode.vdisplay == PANEL_HEIGHT);
    CHECK(result.mode.htotal == PANEL_HTOTAL && result.mode.vtotal == PANEL_VTOTAL);
    CHECK(result.mode.hsync_start == PANEL_HSTART && result.mode.hsync_end == PANEL_HEND);
    CHECK(result.mode.vsync_start == PANEL_VSTART && result.mode.vsync_end == PANEL_VEND);
    CHECK(result.mode.flags == panel.flags);
    close(fd);
    static const char ok[] = "MIDB147PCE51: virtual KMS 1024x600 page flip complete\n";
    return write(1, ok, sizeof(ok) - 1) == sizeof(ok) - 1;
}
