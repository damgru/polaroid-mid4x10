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

static bool vm_valid(cros_gralloc_handle_t h)
{
    if (!h || h->num_planes != 1 || h->numFds != (h->reserved_region_size ? 2 : 1) ||
        h->format_modifier != DRM_FORMAT_MOD_LINEAR || h->tiling || h->offsets[0] ||
        (h->use_flags & BO_USE_PROTECTED) || (h->usage & GRALLOC_USAGE_PROTECTED) ||
        !h->width || !h->height || !h->id || !h->strides[0])
        return false;
    const uint32_t expected = cros_gralloc_convert_format(h->droid_format);
    if (expected == DRM_FORMAT_FLEX_IMPLEMENTATION_DEFINED) {
        if (h->format != DRM_FORMAT_XBGR8888) return false;
    } else if (expected != h->format) {
        return false;
    }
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
static bool vm_alloc_ok(uint32_t w, uint32_t h, uint32_t format, uint64_t extra)
{
    constexpr uint64_t limit = 256ULL << 20;
    const unsigned bpp = vm_pixel_size(format);
    if (!bpp || !w || !h || w > limit || h > limit ||
        extra > limit - sizeof(cros_gralloc_buffer_metadata)) return false;
    const uint64_t pitch = ((uint64_t(w) + 63) & ~63ULL) * bpp;
    const uint64_t lines = (uint64_t(h) + 63) & ~63ULL;
    return pitch * lines <= limit - sizeof(cros_gralloc_buffer_metadata) - extra;
}
