// Accessed only under cros_gralloc_driver::mutex_. One driver instance per process.
#include <sys/ioctl.h>
#include <linux/dma-buf.h>
#include <unordered_map>

namespace {
struct VmAccess {
    uint32_t flags;
    uint32_t depth;
    bool active;
};
static std::unordered_map<cros_gralloc_buffer *, VmAccess> vm_access;

static int vm_sync(cros_gralloc_buffer *b, VmAccess &s, bool begin)
{
    if (s.active == begin) return 0;
    dma_buf_sync sync = {};
    sync.flags = begin ? DMA_BUF_SYNC_START : DMA_BUF_SYNC_END;
    if (s.flags & BO_MAP_READ) sync.flags |= DMA_BUF_SYNC_READ;
    if (s.flags & BO_MAP_WRITE) sync.flags |= DMA_BUF_SYNC_WRITE;
    // The buffer owns a clone of the original PRIME fd for the mapping lifetime.
    const int fd = b->get_plane_fd(0);
    int ret;
    do {
        ret = ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync);
    } while (ret < 0 && (errno == EINTR || errno == EAGAIN));
    if (ret < 0) return -errno;
    s.active = begin;
    return 0;
}

static int vm_lock(cros_gralloc_buffer *b, const rectangle *r, uint32_t flags,
                   uint8_t *addr[DRV_MAX_PLANES])
{
    if (!addr || !flags || flags & ~BO_MAP_READ_WRITE ||
        !vm_rect(r, b->get_width(), b->get_height())) return -EINVAL;
    auto it = vm_access.find(b);
    if (it != vm_access.end() &&
        (flags != BO_MAP_READ || it->second.flags != BO_MAP_READ ||
         it->second.depth == UINT32_MAX || !it->second.active)) return -EBUSY;
    int ret = b->lock(r, flags, addr);
    if (ret) return ret;
    if (it != vm_access.end()) {
        ++it->second.depth;
        return 0;
    }
    VmAccess s{flags, 1, false};
    ret = vm_sync(b, s, true);
    if (ret) {
        b->unlock();
        memset(addr, 0, DRV_MAX_PLANES * sizeof(*addr));
        return ret;
    }
    vm_access.emplace(b, s);
    return 0;
}

static int vm_unlock(cros_gralloc_buffer *b)
{
    auto it = vm_access.find(b);
    if (it == vm_access.end()) return -EINVAL;
    if (it->second.depth == 1) {
        int ret = vm_sync(b, it->second, false);
        if (ret) return ret;
        vm_access.erase(it);
    } else {
        --it->second.depth;
    }
    return b->unlock();
}

static int vm_refresh(cros_gralloc_buffer *b)
{
    auto it = vm_access.find(b);
    if (it == vm_access.end() || it->second.depth != 1) return -EINVAL;
    // flushLockedBuffer and rereadLockedBuffer both leave the CPU lock held.
    int ret = vm_sync(b, it->second, false);
    return ret ? ret : vm_sync(b, it->second, true);
}

static void vm_finish(cros_gralloc_buffer *b)
{
    auto it = vm_access.find(b);
    if (it == vm_access.end()) return;
    if (vm_sync(b, it->second, false))
        ALOGE("VKMS client failed to end CPU access during final release");
    vm_access.erase(it);
}
}  // namespace
