// QEMU only. Read the simulated RK3126 frames through the ARM32 V4L2 ABI.
#include <errno.h>
#include "camera_preview.h"
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <unistd.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "CIF client failure line %d errno %d: %s\n", __LINE__, errno, #test); goto out; \
} } while (0)

enum { WIDTH = 640, HEIGHT = 480 };

static int trigger(unsigned slot)
{
    int fd = open("/sys/module/mid4x10_camera_test/parameters/frame", O_WRONLY);
    if (fd < 0) return -1;
    char value = '0' + slot;
    ssize_t n = write(fd, &value, 1);
    int error = errno;
    if (close(fd)) return -1;
    return n == 1 ? 1 : (n < 0 && error == EINVAL ? 0 : -1);
}

static int matches(const uint8_t *data, unsigned bytes, unsigned plane, unsigned slot)
{
    for (unsigned y = 0; y < bytes / WIDTH; ++y) {
        for (unsigned x = 0; x < WIDTH; ++x) {
            unsigned base = plane ? (x & 1 ? 192 + x : 64 + y) : x + y;
            if (data[y * WIDTH + x] != (uint8_t)(base + slot)) {
                dprintf(1, "CIF slot %u plane %u mismatch at %u,%u\n", slot, plane, x, y);
                return 0;
            }
        }
    }
    return 1;
}

// Consume only exported plane descriptors in the child. Keep ownership of
// the dequeued V4L2 buffer until the reader has finished both CPU accesses.
static int consume(int video, void *maps[2][2], const int planes[2],
                   const unsigned size[2], unsigned slot)
{
    int ok = 0;
    CHECK(!close(video));
    for (unsigned i = 0; i < 2; ++i)
        for (unsigned j = 0; j < 2; ++j)
            CHECK(!munmap(maps[i][j], size[j]));
    for (unsigned j = 0; j < 2; ++j) {
        struct dma_buf_sync sync = {.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ};
        void *base = mmap(NULL, size[j], PROT_READ, MAP_SHARED, planes[j], 0);
        CHECK(base != MAP_FAILED);
        CHECK(!ioctl(planes[j], DMA_BUF_IOCTL_SYNC, &sync));
        int valid = matches(base, size[j], j, slot);
        sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
        CHECK(!ioctl(planes[j], DMA_BUF_IOCTL_SYNC, &sync));
        CHECK(!munmap(base, size[j]) && valid);
    }
    ok = 1;
out:
    return ok;
}

static int share(int fd, void *maps[2][2], const unsigned size[2], unsigned slot)
{
    int planes[2] = {-1, -1}, ok = 0, status;
    for (unsigned j = 0; j < 2; ++j) {
        struct v4l2_exportbuffer exp = {
            .type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, .index = slot,
            .plane = j, .flags = O_RDONLY | O_CLOEXEC,
        };
        CHECK(!ioctl(fd, VIDIOC_EXPBUF, &exp));
        planes[j] = exp.fd;
    }
    pid_t pid = fork();
    CHECK(pid >= 0);
    if (!pid) _exit(consume(fd, maps, planes, size, slot) ? 0 : 1);
    CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && !WEXITSTATUS(status));
    ok = 1;
out:
    for (unsigned j = 0; j < 2; ++j)
        if (planes[j] >= 0 && close(planes[j])) ok = 0;
    return ok;
}

static int capture(int fd, unsigned fourcc)
{
    const unsigned size[] = {WIDTH * HEIGHT, WIDTH * (fourcc == V4L2_PIX_FMT_NV12M ? HEIGHT / 2 : HEIGHT)};
    struct v4l2_format fmt = {.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE};
    struct v4l2_pix_format_mplane *pix = &fmt.fmt.pix_mp;
    struct v4l2_requestbuffers req = {.type = fmt.type, .memory = V4L2_MEMORY_MMAP, .count = 2};
    void *maps[2][2] = {{MAP_FAILED, MAP_FAILED}, {MAP_FAILED, MAP_FAILED}};
    int allocated = 0, streaming = 0, ok = 0;

    pix->width = WIDTH;
    pix->height = HEIGHT;
    pix->pixelformat = fourcc;
    pix->field = V4L2_FIELD_NONE;
    CHECK(!ioctl(fd, VIDIOC_S_FMT, &fmt));
    CHECK(pix->width == WIDTH && pix->height == HEIGHT && pix->pixelformat == fourcc);
    CHECK(pix->num_planes == 2 && pix->field == V4L2_FIELD_NONE);
    for (unsigned j = 0; j < 2; ++j)
        CHECK(pix->plane_fmt[j].bytesperline == WIDTH && pix->plane_fmt[j].sizeimage == size[j]);
    CHECK(!ioctl(fd, VIDIOC_REQBUFS, &req));
    allocated = 1;
    CHECK(req.count >= 2);
    for (unsigned i = 0; i < 2; ++i) {
        struct v4l2_plane planes[2] = {0};
        struct v4l2_buffer b = {.type = fmt.type, .memory = req.memory, .index = i,
                                .length = 2, .m.planes = planes};
        CHECK(!ioctl(fd, VIDIOC_QUERYBUF, &b) && b.length == 2);
        for (unsigned j = 0; j < 2; ++j) {
            CHECK(planes[j].length >= size[j]);
            maps[i][j] = mmap64(NULL, size[j], PROT_READ | PROT_WRITE, MAP_SHARED,
                                fd, planes[j].m.mem_offset);
            CHECK(maps[i][j] != MAP_FAILED);
        }
        CHECK(!ioctl(fd, VIDIOC_QBUF, &b));
    }
    CHECK(trigger(0) == 0);
    CHECK(!ioctl(fd, VIDIOC_STREAMON, &fmt.type));
    streaming = 1;
    for (unsigned i = 0; i < 2; ++i) {
        struct pollfd p = {.fd = fd, .events = POLLIN};
        struct v4l2_plane planes[2] = {0};
        struct v4l2_buffer b = {.type = fmt.type, .memory = req.memory, .length = 2, .m.planes = planes};
        CHECK(!poll(&p, 1, 0));
        CHECK(trigger(2) == 0);
        CHECK(trigger(i) == 1);
        CHECK(poll(&p, 1, 2000) == 1 && (p.revents & POLLIN));
        CHECK(!ioctl(fd, VIDIOC_DQBUF, &b));
        CHECK(b.index == i && b.sequence == i && b.length == 2 && !(b.flags & V4L2_BUF_FLAG_ERROR));
        for (unsigned j = 0; j < 2; ++j) {
            CHECK(!planes[j].data_offset && planes[j].bytesused == size[j]);
            CHECK(matches(maps[i][j], size[j], j, i));
        }
        CHECK(share(fd, maps, size, i));
#ifdef CAMERA_METADATA_TEST
        extern int camera_metadata_capture(const uint8_t *, const uint8_t *, int, int64_t, int);
        CHECK((b.flags & V4L2_BUF_FLAG_TIMESTAMP_MASK) == V4L2_BUF_FLAG_TIMESTAMP_MONOTONIC);
        int64_t ns = (int64_t)b.timestamp.tv_sec * 1000000000 + b.timestamp.tv_usec * 1000;
        CHECK(camera_metadata_capture(maps[i][0], maps[i][1], fourcc == V4L2_PIX_FMT_NV16M,
                                      ns, i ? 92 : 95));
#elif defined(CAMERA_JPEG)
        extern int camera_jpeg_probe(const uint8_t *, const uint8_t *, int);
        CHECK(camera_jpeg_probe(maps[i][0], maps[i][1], fourcc == V4L2_PIX_FMT_NV16M));
#endif
#ifdef CAMERA_PREVIEW
        CHECK(!gralloc_camera_preview(maps[i][0], maps[i][1], i,
                                      fourcc == V4L2_PIX_FMT_NV16M, camera_show));
#elif defined(CAMERA_GRALLOC)
        extern int gralloc_camera_frame(const uint8_t *, const uint8_t *, unsigned, int);
        CHECK(!gralloc_camera_frame(maps[i][0], maps[i][1], i, fourcc == V4L2_PIX_FMT_NV16M));
#endif
        CHECK(!ioctl(fd, VIDIOC_QBUF, &b));
    }
    ok = 1;
out:
    if (streaming && ioctl(fd, VIDIOC_STREAMOFF, &fmt.type)) ok = 0;
    for (unsigned i = 0; i < 2; ++i)
        for (unsigned j = 0; j < 2; ++j)
            if (maps[i][j] != MAP_FAILED && munmap(maps[i][j], size[j])) ok = 0;
    req.count = 0;
    if (allocated && ioctl(fd, VIDIOC_REQBUFS, &req)) ok = 0;
    return ok;
}

int camera_client(void)
{
    struct v4l2_capability cap = {0};
    unsigned required = V4L2_CAP_VIDEO_CAPTURE_MPLANE | V4L2_CAP_STREAMING;
    int ok = 0;
    int fd = open("/dev/video0", O_RDWR | O_NONBLOCK);
    if (fd < 0 && errno == ENOENT) {
        unsigned major_id, minor_id;
        char dev[48];
        fd = open("/sys/class/video4linux/video0/dev", O_RDONLY);
        CHECK(fd >= 0);
        ssize_t n = read(fd, dev, sizeof(dev) - 1);
        CHECK(n > 0);
        dev[n] = 0;
        close(fd);
        fd = -1;
        CHECK(sscanf(dev, "%u:%u", &major_id, &minor_id) == 2);
        CHECK(!mknod("/dev/video0", S_IFCHR | 0600, makedev(major_id, minor_id)));
        fd = open("/dev/video0", O_RDWR | O_NONBLOCK);
    }
    CHECK(fd >= 0 && !ioctl(fd, VIDIOC_QUERYCAP, &cap));
    CHECK(!memcmp(cap.driver, "virtual-cif", sizeof("virtual-cif")));
    CHECK((cap.device_caps & required) == required);
#ifdef CAMERA_METADATA_TEST
    extern int camera_metadata_probe(void);
    CHECK(camera_metadata_probe());
#endif
    CHECK(capture(fd, V4L2_PIX_FMT_NV12M));
    CHECK(capture(fd, V4L2_PIX_FMT_NV16M));
#ifdef CAMERA_PREVIEW
    CHECK(camera_display_stop());
#endif
#ifdef CAMERA_METADATA_TEST
    dprintf(1, "CIF Android request and result metadata verified\n");
#endif
#ifdef CAMERA_GRALLOC
    dprintf(1, "CIF flexible gralloc import verified\n");
#endif
#ifdef CAMERA_JPEG
    dprintf(1, "CIF JPEG four VGA blobs decoded\n");
#ifdef CAMERA_GRALLOC
    dprintf(1, "CIF JPEG gralloc BLOB reimport verified\n");
#endif
#endif
    dprintf(1, "Bionic V4L2 NV12M and NV16M bytes verified\n");
    dprintf(1, "CIF DMA-BUF reader verified four frames\n");
    ok = 1;
out:
    if (fd >= 0 && close(fd)) ok = 0;
    return ok;
}
