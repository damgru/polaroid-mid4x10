// QEMU-only probe. No changes to DRM policy or device permissions.
#include <drm/drm.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "VKMS failure line %d errno %d: %s\n", __LINE__, errno, #test); return 0; \
} } while (0)

static int open_node(const char *node, unsigned expected)
{
    char path[128], data[32], name[16] = {0};
    unsigned major, minor;
    snprintf(path, sizeof(path), "/sys/class/drm/%s/dev", node);
    int sys = open(path, O_RDONLY | O_CLOEXEC);
    if (sys < 0) {
        dprintf(1, "Missing %s errno %d\n", path, errno);
        return -1;
    }
    int n = read(sys, data, sizeof(data) - 1);
    close(sys);
    if (n <= 0) return -1;
    data[n] = 0;
    if (sscanf(data, "%u:%u", &major, &minor) != 2 || major != 226 || minor != expected)
        return -1;
    // No devtmpfs in this profile. Mirror only confirmed kernel registrations.
    snprintf(path, sizeof(path), "/dev/dri/%s", node);
    if (mknod(path, S_IFCHR | 0600, makedev(major, minor))) return -1;
    int fd = open(path, O_RDWR | O_CLOEXEC);
    struct drm_version ver = {.name_len = sizeof(name)-1, .name = name};
    struct drm_get_cap cap = {.capability = DRM_CAP_PRIME};
    if (fd < 0 || ioctl(fd, DRM_IOCTL_VERSION, &ver) || strcmp(name, "vkms") ||
        ioctl(fd, DRM_IOCTL_GET_CAP, &cap) || (cap.value & 3) != 3)
        return -1;
    dprintf(1, "%s %u:%u %s PRIME import/export\n", path, major, minor, name);
    return fd;
}

static int access_buffer(int fd, size_t size, int write, unsigned char seed)
{
    struct dma_buf_sync sync = {.flags = write ? DMA_BUF_SYNC_WRITE : DMA_BUF_SYNC_READ};
    unsigned char *map = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (map == MAP_FAILED || ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync)) return 0;
    for (size_t i = 0; i < size; i++) {
        unsigned char value = (unsigned char)(i * 13 + (i >> 7) + seed);
        if (write) map[i] = value;
        else if (map[i] != value) return 0;
    }
    sync.flags |= DMA_BUF_SYNC_END;
    return !ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync) && !munmap(map, size);
}

int vkms_prime_ready(void)
{
    CHECK(!mkdir("/dev/dri", 0755));
    int card = open_node("card0", 0);
    CHECK(card >= 0);
    int render = open_node("renderD128", 128);
    CHECK(render >= 0);
    struct drm_mode_create_dumb bo = {.width = 1024, .height = 600, .bpp = 32};
    CHECK(!ioctl(card, DRM_IOCTL_MODE_CREATE_DUMB, &bo));
    CHECK(bo.pitch >= 4096 && bo.size >= 600U * bo.pitch && bo.size <= (4U << 20));
    struct drm_prime_handle tx = {.handle = bo.handle, .flags = DRM_CLOEXEC | DRM_RDWR};
    CHECK(!ioctl(card, DRM_IOCTL_PRIME_HANDLE_TO_FD, &tx));
    CHECK(access_buffer(tx.fd, bo.size, 1, 21));
    struct drm_prime_handle rx = {.fd = tx.fd};
    CHECK(!ioctl(render, DRM_IOCTL_PRIME_FD_TO_HANDLE, &rx) && rx.handle);
    struct drm_prime_handle out = {.handle = rx.handle, .flags = DRM_CLOEXEC | DRM_RDWR};
    CHECK(!ioctl(render, DRM_IOCTL_PRIME_HANDLE_TO_FD, &out));
    struct stat s, t;
    CHECK(!fstat(tx.fd, &s) && !fstat(out.fd, &t) && s.st_ino == t.st_ino && s.st_dev == t.st_dev);
    CHECK(access_buffer(out.fd, bo.size, 0, 21));
    CHECK(access_buffer(out.fd, bo.size, 1, 82));
    CHECK(access_buffer(tx.fd, bo.size, 0, 82));
    dprintf(1, "VKMS PRIME card0 -> renderD128 -> DMA-BUF mmap verified both ways, %u bytes\n",
           (unsigned)bo.size);
    close(tx.fd);
    close(out.fd);
    close(render);
    close(card);
    return 1;
}
