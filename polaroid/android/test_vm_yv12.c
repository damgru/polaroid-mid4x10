// Host harness. Compile with the extracted VM DRI layout and winsys functions.
// Synthetic memfds exercise mmap, size, offset, identity and cleanup. Mock only
// the DMA-BUF cache sync ioctl, which requires an actual exporter on the VM.
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <linux/dma-buf.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#define DETECT_OS_POSIX 1
#define CALLOC_STRUCT(x) calloc(1, sizeof(struct x))
#define FREE free
#define align_free free
#define PIPE_MAP_READ 1
#define PIPE_MAP_WRITE 2
#define PIPE_BIND_SAMPLER_VIEW 8
#define WINSYS_HANDLE_TYPE_FD 2
#define DRM_FORMAT_MOD_INVALID UINT64_MAX
#define DRM_FORMAT_MOD_LINEAR 0
#define DRM_FORMAT_YVU420 0x32315659

enum pipe_format {
    PIPE_FORMAT_R8G8B8A8_UNORM, PIPE_FORMAT_R8G8B8X8_UNORM,
    PIPE_FORMAT_B8G8R8A8_UNORM, PIPE_FORMAT_B8G8R8X8_UNORM,
    PIPE_FORMAT_R8_UNORM, PIPE_FORMAT_IYUV
};
struct pipe_resource { unsigned width0, height0, bind; enum pipe_format format; };
struct winsys_handle {
    unsigned type, offset, stride, plane;
    int handle;
    uint64_t modifier, format;
};
struct sw_displaytarget;
struct sw_winsys { void (*displaytarget_unmap)(struct sw_winsys *, struct sw_displaytarget *); };
struct callbacks {
    void (*get_image)(void *, int, int, int, int, int, void *);
    void (*put_image2)(void *, void *, int, int, int, int, int);
};
struct dri_sw_winsys { struct callbacks *lf; };
#define dri_sw_winsys(x) ((struct dri_sw_winsys *)(x))
#define dri_sw_displaytarget(x) ((struct dri_sw_displaytarget *)(x))

static int active, duplicates, mappings;
static bool fail_sync, fail_map;

static int sync_ioctl(int fd, unsigned long op, struct dma_buf_sync *sync)
{
    assert(fd >= 0 && op == DMA_BUF_IOCTL_SYNC);
    if (fail_sync) {
        errno = EIO;
        return -1;
    }
    active += (sync->flags & DMA_BUF_SYNC_END) ? -1 : 1;
    return 0;
}

static int os_dupfd_cloexec(int fd)
{
    int copy = dup(fd);
    if (copy >= 0) duplicates++;
    return copy;
}

static void checked_close(int fd)
{
    assert(!close(fd));
    duplicates--;
}

static void *checked_mmap(void *addr, size_t size, int prot, int flags, int fd, off_t offset)
{
    if (fail_map) return MAP_FAILED;
    void *base = mmap(addr, size, prot, flags, fd, offset);
    if (base != MAP_FAILED) mappings++;
    return base;
}

static void checked_munmap(void *addr, size_t size)
{
    assert(!munmap(addr, size));
    mappings--;
}

#define mmap checked_mmap
#define munmap checked_munmap
#define ioctl sync_ioctl
#define close checked_close
#include "actual.inc"
#undef close

#define LAYOUT(w, h) vm_yv12_layout(w, h, DRM_FORMAT_YVU420, 0, fds, 3, strides, offsets)

static void layout(int fd, int unrelated)
{
    int fds[] = {fd, dup(fd), dup(fd)};
    int offsets[] = {0, 73728, 92160};
    int strides[] = {384, 192, 192};
    assert(!ftruncate(fd, 122880));
    assert(LAYOUT(384, 192));
    assert(!LAYOUT(385, 192) && !LAYOUT(384, 191) && !LAYOUT(0, 192));
    assert(!LAYOUT(4098, 192) && !LAYOUT(384, INT32_MAX));
    assert(!vm_yv12_layout(384, 192, 0, 0, fds, 3, strides, offsets));
    assert(!vm_yv12_layout(384, 192, DRM_FORMAT_YVU420, 1, fds, 3, strides, offsets));
    assert(!vm_yv12_layout(384, 192, DRM_FORMAT_YVU420, 0, fds, 2, strides, offsets));
    for (int i = 0; i < 3; i++) {
        offsets[i]++;
        assert(!LAYOUT(384, 192));
        offsets[i]--;
        strides[i]--;
        assert(!LAYOUT(384, 192));
        strides[i]++;
    }
    assert(!ftruncate(fd, 122879) && !LAYOUT(384, 192));
    assert(!ftruncate(fd, 122880) && !ftruncate(unrelated, 122880));
    close(fds[1]);
    fds[1] = unrelated;
    assert(!LAYOUT(384, 192));
    close(fds[2]);
}

static void padded_video(int fd)
{
    int fds[] = {fd, fd, fd};
    int strides[] = {192, 96, 96};
    int offsets[] = {0, 18432, 23040};
    assert(!ftruncate(fd, 36864) && LAYOUT(160, 96));
    for (int i = 0; i < 3; i++) {
        unsigned width = i ? 80 : 160, height = i ? 48 : 96;
        unsigned pitch = strides[i];
        strides[i] = width;
        assert(!LAYOUT(160, 96));
        strides[i] = pitch;
        struct sw_winsys ws = {dri_sw_displaytarget_unmap};
        struct pipe_resource t = {width, height, PIPE_BIND_SAMPLER_VIEW, PIPE_FORMAT_R8_UNORM};
        struct winsys_handle h = {.type = WINSYS_HANDLE_TYPE_FD, .handle = fd, .offset = offsets[i],
                                  .stride = pitch, .plane = i, .format = PIPE_FORMAT_IYUV};
        for (int pass = 0; pass < 2; pass++) {
            uint8_t row[192];
            memset(row, pass ? 255 : 0, pitch);
            for (unsigned y = 0; y < height; y++) {
                memset(row, y + 1, width);
                assert(pwrite(fd, row, pitch, offsets[i] + y * pitch) == pitch);
            }
            unsigned stride = 0;
            struct sw_displaytarget *dt = dri_sw_displaytarget_from_handle(&ws, &t, &h, &stride);
            assert(dt && stride == pitch);
            uint8_t *bytes = dri_sw_displaytarget_map(&ws, dt, PIPE_MAP_READ);
            assert(bytes);
            for (unsigned y = 0; y < height; y++) {
                memset(row, y + 1, width);
                assert(!memcmp(bytes + y * stride, row, pitch));
            }
            dri_sw_displaytarget_unmap(&ws, dt);
            dri_sw_displaytarget_destroy(&ws, dt);
            assert(!duplicates && !mappings && !active);
        }
    }
}

#undef LAYOUT

static void exercise(int fd, unsigned plane, unsigned offset, unsigned pitch, unsigned height)
{
    struct sw_winsys ws = {dri_sw_displaytarget_unmap};
    bool video = plane < 3;
    struct pipe_resource t = {video ? pitch : pitch / 4, height, PIPE_BIND_SAMPLER_VIEW,
                              video ? PIPE_FORMAT_R8_UNORM : PIPE_FORMAT_R8G8B8A8_UNORM};
    struct winsys_handle h = {.type = WINSYS_HANDLE_TYPE_FD, .handle = fd, .offset = offset,
                              .stride = pitch, .plane = plane,
                              .format = video ? PIPE_FORMAT_IYUV : t.format};
    unsigned stride = 0;
#define IMPORT() dri_sw_displaytarget_from_handle(&ws, &t, &h, &stride)
    unsigned end = offset + pitch * height;
    assert(!ftruncate(fd, end - 1) && !IMPORT());
    assert(!ftruncate(fd, end));
    h.stride--;
    assert(!IMPORT());
    h.stride++;
    h.offset = UINT32_MAX;
    assert(!IMPORT());
    h.offset = offset;
    h.modifier = 42;
    assert(!IMPORT());
    h.modifier = 0;
    if (video) {
        h.format = PIPE_FORMAT_R8_UNORM;
        assert(!IMPORT());
        h.format = PIPE_FORMAT_IYUV;
        t.bind = 0;
        assert(!IMPORT());
        t.bind = PIPE_BIND_SAMPLER_VIEW;
    }
    fail_sync = true;
    assert(!IMPORT());
    fail_sync = false;
    fail_map = true;
    assert(!IMPORT());
    fail_map = false;
    uint8_t sample = 128 + plane;
    assert(pwrite(fd, &sample, 1, end - 1) == 1);
    for (int pass = 0; pass < 2; pass++) {
        struct sw_displaytarget *dt = IMPORT();
        assert(dt && stride == pitch);
        uint8_t *bytes = dri_sw_displaytarget_map(&ws, dt, PIPE_MAP_READ);
        assert(bytes && bytes[pitch * height - 1] == sample);
        assert(bytes == (uint8_t *)dri_sw_displaytarget(dt)->data + offset);
        if (pass) dri_sw_displaytarget_unmap(&ws, dt);
        dri_sw_displaytarget_destroy(&ws, dt);
        assert(!duplicates && !mappings && !active);
    }
}

int main(void)
{
    int fd = memfd_create("pixels", MFD_CLOEXEC);
    int unrelated = memfd_create("other", MFD_CLOEXEC);
    assert(fd >= 0 && unrelated >= 0);
    layout(fd, unrelated);
    padded_video(fd);
    exercise(fd, 0, 0, 384, 192);
    exercise(fd, 1, 73728, 192, 96);
    exercise(fd, 2, 92160, 192, 96);
    exercise(fd, 2, 135520, 224, 121); // 386x242, non-page-aligned Cb
    exercise(fd, 3, 0, 4096, 600); // RGBA control
    close(fd);
    close(unrelated);
    puts("PASS YV12 layout, offset, mapping lifecycle and RGBA");
}
