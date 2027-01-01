// QEMU VKMS client. Validate linear imports and primary allocation bounds.
#include <linux/dma-buf.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>


static bool vm_fd_size(int fd, uint64_t expected, bool metadata)
{
    struct stat st = {};
    if (fd < 0 || fstat(fd, &st) || st.st_size < 0 || uint64_t(st.st_size) < expected)
        return false;
    // AOSP may use a sealable memfd only for the reserved metadata region.
    if (metadata && S_ISREG(st.st_mode) && uint64_t(st.st_size) == expected &&
        fcntl(fd, F_GET_SEALS) >= 0)
        return true;
    if (!metadata && uint64_t(st.st_size) != expected)
        return false;

    // fstatfs needs access to the unlabeled DMA-BUF filesystem. Instead
    // request a read fence snapshot on the supplied descriptor itself.
    // Close it immediately. This does not replace the acquire-fence wait.
    dma_buf_export_sync_file snapshot = {};
    snapshot.flags = DMA_BUF_SYNC_READ;
    snapshot.fd = -1;
    int ret;
    do {
        ret = ioctl(fd, DMA_BUF_IOCTL_EXPORT_SYNC_FILE, &snapshot);
    } while (ret < 0 && errno == EINTR);
    if (ret != 0 || snapshot.fd < 0)
        return false;
    close(snapshot.fd);
    return true;
}

static unsigned vm_pixel_size(uint32_t format)
{
    switch (format) {
        case DRM_FORMAT_ABGR8888:
        case DRM_FORMAT_ARGB8888:
        case DRM_FORMAT_XBGR8888:
        case DRM_FORMAT_XRGB8888: return 4;
        case DRM_FORMAT_BGR888: return 3;
        case DRM_FORMAT_RGB565: return 2;
        case DRM_FORMAT_R8: return 1;
        default: return 0;
    }
}

#ifdef MID4X10_VM_CAMERA_DUMB
constexpr uint32_t vm_jpeg_bytes = 512 * 1024;
constexpr uint64_t vm_jpeg_flags = BO_USE_CAMERA_WRITE | BO_USE_SW_WRITE_OFTEN | BO_USE_SW_READ_OFTEN;
constexpr uint64_t vm_jpeg_usage = GRALLOC_USAGE_HW_CAMERA_WRITE | GRALLOC_USAGE_SW_WRITE_OFTEN |
                                   GRALLOC_USAGE_SW_READ_OFTEN;

static bool vm_camera_r8(uint32_t format, uint64_t usage, uint64_t flags)
{
    return format == DRM_FORMAT_R8 &&
           ((usage & GRALLOC_USAGE_HW_CAMERA_WRITE) || (flags & BO_USE_CAMERA_WRITE));
}

// The default dumb backend rounds one R8 row up to 64 rows (32 MiB).
// Ask for one 32-bit row with the same byte pitch, keeping R8 metadata.
static int vm_camera_create(struct bo *bo, uint32_t w, uint32_t h, uint32_t format, uint64_t flags)
{
    if (format != DRM_FORMAT_R8 || !(flags & BO_USE_CAMERA_WRITE))
        return drv_dumb_bo_create(bo, w, h, format, flags);
    if (flags != vm_jpeg_flags || w != vm_jpeg_bytes || h != 1)
        return -EINVAL;
    return drv_dumb_bo_create_ex(bo, w, h, format, flags, BO_QUIRK_DUMB32BPP);
}

static void vm_camera_backend(struct driver *drv)
{
    static const struct backend primary = [drv]() {
        struct backend ops = *drv->backend;
        ops.bo_create = vm_camera_create;
        return ops;
    }();
    drv->backend = &primary;
}
#endif

// VKMS only. For a Surface, minigbm resolves HW_COMPOSER to TEXTURE
// without SCANOUT for Android YV12. Both layouts use the same linear BO.
static bool vm_yv12_usage(uint64_t usage, uint64_t flags)
{
    constexpr uint64_t cpu = GRALLOC_USAGE_SW_READ_OFTEN | GRALLOC_USAGE_SW_WRITE_OFTEN;
    constexpr uint64_t surface = cpu | GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_HW_COMPOSER;
    constexpr uint64_t sw = BO_USE_SW_READ_OFTEN | BO_USE_SW_WRITE_OFTEN;
    return (usage == cpu && flags == sw) ||
           (usage == surface && flags == (sw | BO_USE_TEXTURE));
}

// Two views of one camera allocation. Restrict NV12 to the exact CPU
// producer and texture consumer usage exercised by the VGA camera client.
static bool vm_nv12_usage(uint64_t usage, uint64_t flags)
{
#if defined(MID4X10_ROCKCHIP_GRALLOC) && !defined(MID4X10_TEST_ROCKCHIP_VKMS) && !defined(MID4X10_VM_CAMERA_DUMB)
    // Only explicitly selected test drivers use camera imports with the
    // standard dumb backend. Native Rockchip NV12 uses a different layout.
    (void)usage;
    (void)flags;
    return false;
#else
    return usage == (GRALLOC_USAGE_HW_CAMERA_WRITE | GRALLOC_USAGE_HW_TEXTURE |
                     GRALLOC_USAGE_SW_READ_OFTEN | GRALLOC_USAGE_SW_WRITE_OFTEN) &&
           flags == (BO_USE_CAMERA_WRITE | BO_USE_TEXTURE |
                     BO_USE_SW_READ_OFTEN | BO_USE_SW_WRITE_OFTEN);
#endif
}

// Match drv_dumb_bo_create_ex. Both 4:2:0 layouts have contiguous planes
// and 64-byte rows. Only the end of the allocation has 64-line padding.
static uint64_t vm_yuv_bytes(uint32_t w, uint32_t h, uint64_t usage, uint64_t flags, bool nv12)
{
    if (!w || !h || (w | h) & 1 || w > (1U << 28) || h > (1U << 28) ||
        !(nv12 ? vm_nv12_usage(usage, flags) : vm_yv12_usage(usage, flags)))
        return 0;
    return ((uint64_t(w) + 63) & ~63ULL) * ((uint64_t(h) * 3 / 2 + 63) & ~63ULL);
}

static bool vm_yuv_valid(cros_gralloc_handle_t h, unsigned planes)
{
    const bool nv12 = planes == 2;
    const uint64_t bytes = vm_yuv_bytes(h->width, h->height, h->usage, h->use_flags, nv12);
    if (!bytes || h->total_size > (256ULL << 20) || bytes > h->total_size ||
        h->total_size - bytes != h->reserved_region_size)
        return false;
    const uint64_t pitch = (uint64_t(h->width) + 63) & ~63ULL;
    const uint64_t y = pitch * h->height;
    if (h->pixel_stride != pitch || h->strides[0] != pitch || h->sizes[0] != y ||
        h->offsets[1] != y || (!nv12 && h->offsets[2] != y + y / 4))
        return false;
    struct stat first = {}, other = {};
    if (fstat(h->fds[0], &first) || !vm_fd_size(h->fds[0], bytes, false))
        return false;
    for (unsigned i = 1; i < planes; ++i) {
        if (h->strides[i] != (nv12 ? pitch : pitch / 2) || h->sizes[i] != (nv12 ? y / 2 : y / 4) ||
            !vm_fd_size(h->fds[i], bytes, false) || fstat(h->fds[i], &other) ||
            first.st_dev != other.st_dev || first.st_ino != other.st_ino)
            return false;
    }
    return !h->reserved_region_size ||
           (h->reserved_region_size >= sizeof(cros_gralloc_buffer_metadata) &&
            vm_fd_size(h->fds[planes], h->reserved_region_size, true) &&
            !fstat(h->fds[planes], &other) &&
            (first.st_dev != other.st_dev || first.st_ino != other.st_ino));
}

static bool vm_valid(cros_gralloc_handle_t h)
{
    if (!h) return false;
    const int planes = h->format == DRM_FORMAT_YVU420_ANDROID ? 3 :
                       h->format == DRM_FORMAT_NV12 ? 2 : 1;
    if (h->num_planes != unsigned(planes) || h->numFds != planes + (h->reserved_region_size != 0) ||
        h->format_modifier != DRM_FORMAT_MOD_LINEAR || h->tiling || h->offsets[0] ||
        (h->use_flags & BO_USE_PROTECTED) || (h->usage & GRALLOC_USAGE_PROTECTED) ||
        !h->width || !h->height || !h->id || !h->strides[0])
        return false;
    const uint32_t expected = cros_gralloc_convert_format(h->droid_format);
    if (planes == 2) {
        if (expected != DRM_FORMAT_FLEX_IMPLEMENTATION_DEFINED &&
            expected != DRM_FORMAT_FLEX_YCbCr_420_888) return false;
        return vm_yuv_valid(h, planes);
    }
    if (expected == DRM_FORMAT_FLEX_IMPLEMENTATION_DEFINED) {
        if (h->format != DRM_FORMAT_XBGR8888) return false;
    } else if (expected != h->format) {
        return false;
    }
    if (planes == 3) return vm_yuv_valid(h, planes);
    if (h->droid_format == HAL_PIXEL_FORMAT_BLOB && h->height != 1)
        return false;
    const unsigned bpp = vm_pixel_size(h->format);
    const uint64_t visible = uint64_t(h->strides[0]) * h->height;
    if (!bpp || uint64_t(h->width) * bpp > h->strides[0] ||
        h->strides[0] % bpp || h->pixel_stride != h->strides[0] / bpp ||
        h->sizes[0] != visible || h->total_size > 256ULL * 1024 * 1024 ||
        h->total_size < h->reserved_region_size ||
        h->total_size - h->reserved_region_size < visible)
        return false;
    if (h->reserved_region_size &&
        (h->reserved_region_size < sizeof(cros_gralloc_buffer_metadata) ||
         !vm_fd_size(h->fds[1], h->reserved_region_size, true)))
        return false;
#ifdef MID4X10_VM_CAMERA_DUMB
    if (vm_camera_r8(h->format, h->usage, h->use_flags)) {
        if (h->droid_format != HAL_PIXEL_FORMAT_BLOB || h->width != vm_jpeg_bytes ||
            h->usage != vm_jpeg_usage || h->use_flags != vm_jpeg_flags ||
            visible != vm_jpeg_bytes || h->total_size - h->reserved_region_size != vm_jpeg_bytes)
            return false;
        struct stat data = {}, meta = {};
        if (h->reserved_region_size && (fstat(h->fds[0], &data) || fstat(h->fds[1], &meta) ||
            (data.st_dev == meta.st_dev && data.st_ino == meta.st_ino)))
            return false;
    }
#endif
    return vm_fd_size(h->fds[0], h->total_size - h->reserved_region_size, false);
}

static bool vm_same_buffer(cros_gralloc_buffer *buffer, cros_gralloc_handle_t h)
{
    struct stat old_st = {}, new_st = {};
    return !fstat(buffer->get_plane_fd(0), &old_st) && !fstat(h->fds[0], &new_st)
        && old_st.st_dev == new_st.st_dev && old_st.st_ino == new_st.st_ino
        && buffer->get_width() == h->width && buffer->get_height() == h->height
        && buffer->get_format() == h->format && buffer->get_plane_stride(0) == h->strides[0]
        && buffer->get_android_format() == h->droid_format
        && buffer->get_android_usage() == h->usage && buffer->get_total_size() == h->total_size;
}

static bool vm_rect(const rectangle *r, uint32_t width, uint32_t height)
{
    if (!r) return false;
    if (!r->x && !r->y && !r->width && !r->height) return true;
    return r->x < width && r->y < height && r->width && r->height &&
           r->width <= width - r->x && r->height <= height - r->y;
}

// VKMS uses 64-pixel tiles, 32-bit sizes and dumb buffers. Cap the padded size
// before invoking the kernel or sizing the reserved metadata allocation.
static bool vm_alloc_ok(uint32_t w, uint32_t h, uint32_t format, uint64_t extra,
                        uint64_t usage = 0, uint64_t flags = 0, int droid_format = 0)
{
    constexpr uint64_t limit = 256ULL << 20;
#ifdef MID4X10_VM_CAMERA_DUMB
    if (vm_camera_r8(format, usage, flags))
        return droid_format == HAL_PIXEL_FORMAT_BLOB && w == vm_jpeg_bytes && h == 1 &&
               usage == vm_jpeg_usage && flags == vm_jpeg_flags &&
               extra <= limit - sizeof(cros_gralloc_buffer_metadata) - vm_jpeg_bytes;
#else
    (void)droid_format;
#endif
    if (format == DRM_FORMAT_YVU420_ANDROID || format == DRM_FORMAT_NV12) {
        const uint64_t bytes = vm_yuv_bytes(w, h, usage, flags, format == DRM_FORMAT_NV12);
        return bytes && extra <= limit - sizeof(cros_gralloc_buffer_metadata) &&
               bytes <= limit - sizeof(cros_gralloc_buffer_metadata) - extra;
    }
    const unsigned bpp = vm_pixel_size(format);
    if (!bpp || !w || !h || w > limit || h > limit ||
        extra > limit - sizeof(cros_gralloc_buffer_metadata)) return false;
    const uint64_t pitch = ((uint64_t(w) + 63) & ~63ULL) * bpp;
    const uint64_t lines = (uint64_t(h) + 63) & ~63ULL;
    return pitch * lines <= limit - sizeof(cros_gralloc_buffer_metadata) - extra;
}
