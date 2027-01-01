// QEMU-only Android HAL and Mesa metadata exchange. The caller owns the returned fd.
#include <drm_fourcc.h>
#include <fcntl.h>
#include <hardware/gralloc.h>
#include <linux/dma-buf.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <string.h>
#include <unistd.h>
#include "util/u_gralloc/u_gralloc.h"
#include "../android/MidCameraYuv.h"
#include "camera_preview.h"

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "gralloc failure: %s\n", #test); return -1; \
} } while (0)

// Check flexible video and camera buffers, including row padding and UV order.
#ifdef MAPPER5_TEST
extern int check_mapper(buffer_handle_t, int, int, int, uint32_t, int, const int *, const int *);
#define VERIFY_MAPPER() CHECK(check_mapper(consumer, width, height, stride, info.drm_fourcc, \
                                            info.num_planes, info.offsets, info.strides) == 0)
#else
#define VERIFY_MAPPER() ((void)0)
#endif

struct camera_frame {
    const uint8_t *y, *uv;
    unsigned slot;
    int is_422;
    preview_fn preview;
};

static uint8_t expected_byte(const struct camera_frame *frame, int plane, int row, int col)
{
    if (!frame) return plane ? ((col & 1) ? 0xb9 : 0x37) : (row & 255);
    if (!plane) return row + col + frame->slot;
    if (col & 1) return 192 + col + frame->slot;
    if (!frame->is_422) return 64 + row + frame->slot;
    uint8_t top = 64 + 2 * row + frame->slot;
    return (top + (uint8_t)(top + 1) + 1) / 2;
}

static int check_yuv(const gralloc_module_t *hal, alloc_device_t *allocator,
                     struct u_gralloc *mesa, int width, int height, int format, int use,
                     const struct camera_frame *frame)
{
    buffer_handle_t handle = NULL;
    int stride = 0;
    int usage = GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_SW_WRITE_OFTEN | GRALLOC_USAGE_SW_READ_OFTEN | use;
    CHECK(allocator->alloc(allocator, width, height, format, usage, &handle, &stride) == 0);
    CHECK(handle && stride >= width);
    if (width == 854)
        CHECK(stride > width);
    struct android_ycbcr view = {0};
    CHECK(hal->lock_ycbcr(hal, handle, GRALLOC_USAGE_SW_WRITE_OFTEN, 0, 0,
                          width, height, &view) == 0);
    CHECK(view.y && view.cb && view.cr && view.chroma_step == 2);
    CHECK(view.ystride >= width && view.cstride >= width);
    CHECK((uint8_t *)view.cr == (uint8_t *)view.cb + 1);
    if (frame) {
        CHECK(mid_camera_yuv(frame->y, width * height, width,
                             frame->uv, width * height / (frame->is_422 ? 1 : 2), width,
                             width, height, frame->is_422, &view));
    } else {
        for (int row = 0; row < height; ++row)
            memset((uint8_t *)view.y + row * view.ystride, row & 255, width);
        for (int row = 0; row < height / 2; ++row) {
            for (int col = 0; col < width; col += 2) {
                ((uint8_t *)view.cb)[row * view.cstride + col] = 0x37;
                ((uint8_t *)view.cr)[row * view.cstride + col] = 0xb9;
            }
        }
    }
    CHECK(hal->unlock(hal, handle) == 0);
    // Drop the producer record before importing the duplicated native handle.
    native_handle_t *consumer = native_handle_clone(handle);
    CHECK(consumer && consumer->data[0] != handle->data[0]);
    CHECK(allocator->free(allocator, handle) == 0);
    CHECK(hal->registerBuffer(hal, consumer) == 0);
    struct u_gralloc_buffer_handle input = {
        .handle = consumer, .hal_format = format, .pixel_stride = stride
    };
    struct u_gralloc_buffer_basic_info info = {0};
    CHECK(u_gralloc_get_buffer_basic_info(mesa, &input, &info) == 0);
    CHECK(info.drm_fourcc == DRM_FORMAT_NV12 && info.modifier == DRM_FORMAT_MOD_LINEAR);
    CHECK(info.num_planes == 2 && info.offsets[0] == 0);
    CHECK(consumer->numFds >= 2 && info.fds[0] == consumer->data[0] &&
          info.fds[1] == consumer->data[1]);
    CHECK(info.strides[0] == view.ystride && info.strides[1] == view.cstride);
    CHECK(info.offsets[1] >= height * info.strides[0]);
    for (int plane = 0; plane < 2; ++plane) {
        int fd = info.fds[plane];
        struct stat st;
        size_t rows = plane ? height / 2 : height;
        size_t size = info.offsets[plane] + rows * info.strides[plane];
        CHECK(fd >= 0 && fstat(fd, &st) == 0 && st.st_size >= size);
        const uint8_t *base = mmap(NULL, size, PROT_READ, MAP_SHARED, fd, 0);
        CHECK(base != MAP_FAILED);
        struct dma_buf_sync sync = {.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ};
        CHECK(ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
        for (size_t row = 0; row < rows; ++row) {
            const uint8_t *line = base + info.offsets[plane] + row * info.strides[plane];
            for (int col = 0; col < width; ++col)
                CHECK(line[col] == expected_byte(frame, plane, row, col));
        }
        sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
        CHECK(ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
        CHECK(munmap((void *)base, size) == 0);
    }
    if (frame && frame->preview && format == HAL_PIXEL_FORMAT_IMPLEMENTATION_DEFINED) {
        struct android_ycbcr input_view = {0};
        CHECK(!hal->lock_ycbcr(hal, consumer, GRALLOC_USAGE_SW_READ_OFTEN,
                               0, 0, width, height, &input_view));
        CHECK(input_view.chroma_step == 2 && input_view.cb && input_view.y &&
              input_view.cr == (uint8_t *)input_view.cb + 1);
        int shown = frame->preview(input_view.y, input_view.ystride,
                                   input_view.cb, input_view.cstride);
        CHECK(!hal->unlock(hal, consumer) && shown);
    }
    CHECK(hal->unregisterBuffer(hal, consumer) == 0);
    VERIFY_MAPPER();
    CHECK(native_handle_close(consumer) == 0 && native_handle_delete(consumer) == 0);
    return 0;
}

int gralloc_camera_frame(const uint8_t *y, const uint8_t *uv, unsigned slot, int is_422)
{
    return gralloc_camera_preview(y, uv, slot, is_422, NULL);
}

int gralloc_camera_preview(const uint8_t *y, const uint8_t *uv, unsigned slot,
                           int is_422, preview_fn preview)
{
    const hw_module_t *module = NULL;
    alloc_device_t *allocator = NULL;
    struct camera_frame frame = {y, uv, slot, is_422, preview};
    CHECK(hw_get_module(GRALLOC_HARDWARE_MODULE_ID, &module) == 0 && module);
    CHECK(gralloc_open(module, &allocator) == 0 && allocator);
    struct u_gralloc *mesa = u_gralloc_create(U_GRALLOC_TYPE_AUTO);
    CHECK(mesa && u_gralloc_get_type(mesa) == U_GRALLOC_TYPE_CROS);
    int ret = check_yuv((const gralloc_module_t *)module, allocator, mesa, 640, 480,
                        HAL_PIXEL_FORMAT_YCbCr_420_888, GRALLOC_USAGE_HW_CAMERA_WRITE, &frame);
    if (!ret)
        ret = check_yuv((const gralloc_module_t *)module, allocator, mesa, 640, 480,
                        HAL_PIXEL_FORMAT_IMPLEMENTATION_DEFINED, GRALLOC_USAGE_HW_CAMERA_WRITE, &frame);
    u_gralloc_destroy(&mesa);
    CHECK(gralloc_close(allocator) == 0);
    return ret;
}

// Write through the producer mapping, then return only the bytes read from
// the reimported handle. The codec lives in the client, not the HAL probe.
int gralloc_camera_blob(int capacity, size_t (*encode)(uint8_t *, size_t, void *),
                        void *frame, uint8_t *readback)
{
    const hw_module_t *module = NULL;
    alloc_device_t *allocator = NULL;
    buffer_handle_t handle = NULL;
    int stride = 0;
    void *ptr = NULL;
    CHECK(hw_get_module(GRALLOC_HARDWARE_MODULE_ID, &module) == 0 && module);
    CHECK(gralloc_open(module, &allocator) == 0 && allocator);
    const gralloc_module_t *hal = (const gralloc_module_t *)module;
    int usage = GRALLOC_USAGE_HW_CAMERA_WRITE | GRALLOC_USAGE_SW_WRITE_OFTEN |
                GRALLOC_USAGE_SW_READ_OFTEN;
    CHECK(allocator->alloc(allocator, capacity, 1, HAL_PIXEL_FORMAT_BLOB,
                           usage, &handle, &stride) == 0 && handle);
    struct stat st;
    CHECK(handle->numFds >= 1 && fstat(handle->data[0], &st) == 0);
    CHECK(st.st_size == capacity);
    dprintf(1, "CIF JPEG allocation %lld bytes\n", (long long)st.st_size);
    CHECK(hal->lock(hal, handle, GRALLOC_USAGE_SW_WRITE_OFTEN,
                    0, 0, capacity, 1, &ptr) == 0 && ptr);
    size_t size = encode(ptr, capacity, frame);
    CHECK(hal->unlock(hal, handle) == 0);
    CHECK(size && size <= capacity - 8);
    native_handle_t *consumer = native_handle_clone(handle);
    CHECK(consumer && consumer->data[0] != handle->data[0]);
    CHECK(allocator->free(allocator, handle) == 0);
    CHECK(hal->registerBuffer(hal, consumer) == 0);
    ptr = NULL;
    CHECK(hal->lock(hal, consumer, GRALLOC_USAGE_SW_READ_OFTEN,
                    0, 0, capacity, 1, &ptr) == 0 && ptr);
    memcpy(readback, ptr, size);
    memcpy(readback + capacity - 8, (uint8_t *)ptr + capacity - 8, 8);
    CHECK(hal->unlock(hal, consumer) == 0);
    CHECK(hal->unregisterBuffer(hal, consumer) == 0);
    CHECK(native_handle_close(consumer) == 0 && native_handle_delete(consumer) == 0);
    CHECK(gralloc_close(allocator) == 0);
    return (int)size;
}

int gralloc_export(int width, int height)
{
    const int usage = GRALLOC_USAGE_HW_RENDER | GRALLOC_USAGE_HW_COMPOSER |
                      GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_SW_WRITE_OFTEN |
                      GRALLOC_USAGE_SW_READ_OFTEN;
    int stride = 0;
#ifdef ALLOCATOR_TEST
    extern native_handle_t *allocate_remote(int, int, int, int *);
    native_handle_t *handle = allocate_remote(width, height, usage, &stride);
    CHECK(handle);
#endif
    const hw_module_t *module = NULL;
    CHECK(hw_get_module(GRALLOC_HARDWARE_MODULE_ID, &module) == 0);
    CHECK(module && !strcmp(module->name, "CrOS Gralloc"));
    alloc_device_t *allocator = NULL;
    CHECK(gralloc_open(module, &allocator) == 0 && allocator);
    const gralloc_module_t *hal = (const gralloc_module_t *)module;
    struct u_gralloc *mesa = u_gralloc_create(U_GRALLOC_TYPE_AUTO);
    CHECK(mesa && u_gralloc_get_type(mesa) == U_GRALLOC_TYPE_CROS);

    CHECK(check_yuv(hal, allocator, mesa, 854, 480, HAL_PIXEL_FORMAT_YCbCr_420_888, 0, NULL) == 0);
    CHECK(check_yuv(hal, allocator, mesa, 640, 480, HAL_PIXEL_FORMAT_IMPLEMENTATION_DEFINED,
                    GRALLOC_USAGE_HW_CAMERA_WRITE, NULL) == 0);
    dprintf(1, "Mesa CrOS NV12 video and camera planes verified\n");

#ifdef ALLOCATOR_TEST
    CHECK(hal->registerBuffer(hal, handle) == 0);
#else
    buffer_handle_t handle = NULL;
    CHECK(allocator->alloc(allocator, width, height, HAL_PIXEL_FORMAT_RGBA_8888,
                           usage, &handle, &stride) == 0);
#endif
    CHECK(handle && stride == width);
    void *mapping = NULL;
    CHECK(hal->lock(hal, handle, GRALLOC_USAGE_SW_WRITE_OFTEN, 0, 0, width, height,
                    &mapping) == 0 && mapping);
    for (int i = 0; i < width * height; ++i)
        ((uint32_t *)mapping)[i] = 0xffff0000u ^ i;
    CHECK(hal->unlock(hal, handle) == 0);

    // Drop the producer record before importing the duplicated native handle.
    native_handle_t *consumer = native_handle_clone(handle);
    CHECK(consumer && consumer->data[0] != handle->data[0]);
#ifdef ALLOCATOR_TEST
    CHECK(hal->unregisterBuffer(hal, handle) == 0);
    CHECK(native_handle_close(handle) == 0 && native_handle_delete(handle) == 0);
#else
    CHECK(allocator->free(allocator, handle) == 0);
#endif
    CHECK(hal->registerBuffer(hal, consumer) == 0);
    struct u_gralloc_buffer_handle input = {
        .handle = consumer, .hal_format = HAL_PIXEL_FORMAT_RGBA_8888, .pixel_stride = stride
    };
    struct u_gralloc_buffer_basic_info info = {0};
    CHECK(u_gralloc_get_buffer_basic_info(mesa, &input, &info) == 0);
    CHECK(info.drm_fourcc == DRM_FORMAT_ABGR8888 && info.modifier == DRM_FORMAT_MOD_LINEAR);
    CHECK(info.num_planes == 1 && info.fds[0] == consumer->data[0]);
    CHECK(info.offsets[0] == 0 && info.strides[0] == stride * 4);
    int exported = fcntl(info.fds[0], F_DUPFD_CLOEXEC, 0);
    CHECK(exported >= 0);
    CHECK(hal->unregisterBuffer(hal, consumer) == 0);
    VERIFY_MAPPER();
    CHECK(native_handle_close(consumer) == 0 && native_handle_delete(consumer) == 0);
    CHECK(gralloc_close(allocator) == 0);
    u_gralloc_destroy(&mesa);
    dprintf(1, "Mesa CrOS gralloc RGBA metadata verified\n");
    return exported;
}
