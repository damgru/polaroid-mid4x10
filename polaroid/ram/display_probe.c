// QEMU-only KMS exerciser linked against the Android product's Bionic.
#include <drm/drm.h>
#include "camera_preview.h"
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

#ifdef DMA_HEAP_TEST
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <stdio.h>
#ifdef GRALLOC_TEST
#include <drm_fourcc.h>
#endif

static int import_frame(int fd, uint32_t handle, uint32_t *id)
{
#ifdef GRALLOC_TEST
    struct drm_mode_fb_cmd2 fb = {
        .width = PANEL_WIDTH, .height = PANEL_HEIGHT, .pixel_format = DRM_FORMAT_ABGR8888,
        .handles = {handle}, .pitches = {PANEL_WIDTH * 4}
    };
    CHECK(ioctl(fd, DRM_IOCTL_MODE_ADDFB2, &fb) == 0);
#else
    struct drm_mode_fb_cmd fb = {
        .width = PANEL_WIDTH, .height = PANEL_HEIGHT, .pitch = PANEL_WIDTH * 4,
        .bpp = 32, .depth = 24, .handle = handle
    };
    CHECK(ioctl(fd, DRM_IOCTL_MODE_ADDFB, &fb) == 0);
#endif
    *id = fb.fb_id;
    return 1;
}

// Import a userspace allocation, as opposed to a display-owned dumb buffer.
static int shared_framebuffer(int fd, uint32_t *id)
{
    char dev[32] = {0};
    unsigned maj, min;
    int sys = open("/sys/class/dma_heap/default_cma_region/dev", O_RDONLY);
    CHECK(sys >= 0 && read(sys, dev, sizeof(dev) - 1) > 0);
    close(sys);
    CHECK(sscanf(dev, "%u:%u", &maj, &min) == 2 && maj);
    CHECK(mknod("/dev/heap", S_IFCHR | 0600, makedev(maj, min)) == 0);
    int heap = open("/dev/heap", O_RDWR);
    CHECK(heap >= 0);
    struct dma_heap_allocation_data alloc = {
        .len = PANEL_WIDTH * PANEL_HEIGHT * 4, .fd_flags = O_RDWR | O_CLOEXEC
    };
    CHECK(ioctl(heap, DMA_HEAP_IOCTL_ALLOC, &alloc) == 0);
    close(heap);
    volatile uint32_t *pixels = mmap(NULL, alloc.len, PROT_READ | PROT_WRITE,
                                     MAP_SHARED, alloc.fd, 0);
    CHECK(pixels != MAP_FAILED);
    struct dma_buf_sync sync = {.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_RW};
    CHECK(ioctl(alloc.fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
    for (unsigned i = 0; i < PANEL_WIDTH * PANEL_HEIGHT; ++i)
        pixels[i] = 0xff00ff00u ^ i;
    for (unsigned i = 0; i < PANEL_WIDTH * PANEL_HEIGHT; ++i)
        CHECK(pixels[i] == (0xff00ff00u ^ i));
    sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_RW;
    CHECK(ioctl(alloc.fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
    CHECK(munmap((void *)pixels, alloc.len) == 0);
    struct drm_prime_handle prime = {.fd = alloc.fd};
    CHECK(ioctl(fd, DRM_IOCTL_PRIME_FD_TO_HANDLE, &prime) == 0);
    close(alloc.fd);
    return import_frame(fd, prime.handle, id);
}
#endif

#ifdef MINIGBM_TEST
#include "drv.h"
#include <string.h>

#ifdef GRALLOC_TEST
static int export_frame(void)
{
    extern int gralloc_export(int, int);
    if (mkdir("/dev/dri", 0755)) return -1;
    if (mknod("/dev/dri/card0", S_IFCHR | 0600, makedev(226, 0))) return -1;
    return gralloc_export(PANEL_WIDTH, PANEL_HEIGHT);
}
#endif

// The allocator and display controller have independent DRM file handles.
static int minigbm_framebuffer(int display, uint32_t *id, int exported)
{
#ifdef GRALLOC_TEST
    uint32_t pitch = PANEL_WIDTH * 4;
    struct drm_prime_handle prime = {.fd = exported >= 0 ? exported : export_frame()};
    CHECK(prime.fd >= 0 && ioctl(display, DRM_IOCTL_PRIME_FD_TO_HANDLE, &prime) == 0);
#else
    int allocator = open("/dev/card0", O_RDWR | O_CLOEXEC);
    CHECK(allocator >= 0);
    struct driver *drv = drv_create(allocator, NULL);
    CHECK(drv && !strcmp(drv_get_name(drv), "vkms"));
    uint64_t use = BO_USE_RENDERING | BO_USE_SCANOUT | BO_USE_SW_WRITE_OFTEN;
    CHECK(drv_get_combination(drv, DRM_FORMAT_XRGB8888, use));
    struct bo *bo = drv_bo_create(drv, PANEL_WIDTH, PANEL_HEIGHT, DRM_FORMAT_XRGB8888, use);
    CHECK(bo && drv_bo_get_num_planes(bo) == 1);
    uint32_t pitch = drv_bo_get_plane_stride(bo, 0);
    CHECK(pitch == PANEL_WIDTH * 4 && drv_bo_get_plane_offset(bo, 0) == 0);
    CHECK(drv_bo_get_format_modifier(bo) == DRM_FORMAT_MOD_LINEAR);
    struct rectangle rect = {0, 0, PANEL_WIDTH, PANEL_HEIGHT};
    struct mapping *map = NULL;
    volatile uint32_t *pixels = drv_bo_map(bo, &rect, BO_MAP_WRITE, &map, 0);
    CHECK(pixels != MAP_FAILED && map);
    for (unsigned i = 0; i < PANEL_WIDTH * PANEL_HEIGHT; ++i)
        pixels[i] = 0xffff0000u ^ i;
    CHECK(drv_bo_unmap(bo, map) == 0);
    struct drm_prime_handle prime = {.fd = drv_bo_get_plane_fd(bo, 0)};
    CHECK(prime.fd >= 0 && ioctl(display, DRM_IOCTL_PRIME_FD_TO_HANDLE, &prime) == 0);
    drv_bo_destroy(bo);
    drv_destroy(drv);
    close(allocator);
#endif

    // Check lifetime and contents after releasing the allocator's own reference.
    volatile uint32_t *readback = mmap(NULL, pitch * PANEL_HEIGHT, PROT_READ, MAP_SHARED, prime.fd, 0);
    CHECK(readback != MAP_FAILED);
    struct dma_buf_sync sync = {.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ};
    CHECK(ioctl(prime.fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
    for (unsigned i = 0; i < PANEL_WIDTH * PANEL_HEIGHT; ++i)
        CHECK(readback[i] == (0xffff0000u ^ i));
    sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
    CHECK(ioctl(prime.fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
    CHECK(munmap((void *)readback, pitch * PANEL_HEIGHT) == 0);
#ifdef RENDER_TEST
    extern int render_prime(int, int, int);
    CHECK(render_prime(prime.fd, PANEL_WIDTH, PANEL_HEIGHT));
#endif
    close(prime.fd);
    return import_frame(display, prime.handle, id);
}
#endif

int display_ready(void)
{
#ifndef DMA_HEAP_TEST
    CHECK(load("/drm_shmem_helper.ko"));
#endif
    CHECK(load("/vkms.ko"));
    CHECK(mknod("/dev/card0", S_IFCHR | 0600, makedev(226, 0)) == 0);
#ifdef MINIGBM_TEST
    int exported = -1;
#ifdef GRALLOC_FIRST
    exported = export_frame();
    CHECK(exported >= 0);
#endif
#endif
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
#ifdef MINIGBM_TEST
    CHECK(minigbm_framebuffer(fd, &first, exported));
#else
    CHECK(framebuffer(fd, 0xff0000, &first));
#endif
#ifdef DMA_HEAP_TEST
    CHECK(shared_framebuffer(fd, &second));
#else
    CHECK(framebuffer(fd, 0x00ff00, &second));
#endif
    struct drm_mode_crtc state = {
        .set_connectors_ptr = (uintptr_t)&connector, .count_connectors = 1,
        .crtc_id = crtc, .fb_id = first, .mode_valid = 1, .mode = panel
    };
    CHECK(ioctl(fd, DRM_IOCTL_MODE_SETCRTC, &state) == 0);
#ifdef GRALLOC_FIRST
    static const char handoff[] = "VKMS modeset after gralloc opened first\n";
    CHECK(write(1, handoff, sizeof(handoff) - 1) == sizeof(handoff) - 1);
#endif
#ifdef MINIGBM_TEST
    struct drm_mode_crtc active = {.crtc_id = crtc};
    CHECK(ioctl(fd, DRM_IOCTL_MODE_GETCRTC, &active) == 0 && active.fb_id == first);
    static const char mini[] = "MIDB147PCE51: minigbm PRIME framebuffer active\n";
    CHECK(write(1, mini, sizeof(mini) - 1) == sizeof(mini) - 1);
#endif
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
#ifdef ATOMIC_TEST
    extern int atomic_present(int, uint32_t, uint32_t, uint32_t, uint32_t,
                              const struct drm_mode_modeinfo *);
    CHECK(atomic_present(fd, crtc, connector, first, second, &panel));
#endif
#ifdef CAMERA_PREVIEW
    CHECK(camera_display_start(fd, crtc));
#else
    close(fd);
#endif
#ifdef DMA_HEAP_TEST
    static const char dma[] = "MIDB147PCE51: CMA DMA heap PRIME scanout complete\n";
    CHECK(write(1, dma, sizeof(dma) - 1) == sizeof(dma) - 1);
#endif
    static const char ok[] = "MIDB147PCE51: virtual KMS 1024x600 page flip complete\n";
    return write(1, ok, sizeof(ok) - 1) == sizeof(ok) - 1;
}
