// QEMU-only Android ARM request client. VISL produces a test pattern.
#include <errno.h>
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <linux/media.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "V4L2 failure line %d errno %d: %s\n", __LINE__, errno, #test); return 0; \
} } while (0)

enum { WIDTH = 640, HEIGHT = 480 };

static int load(const char *path)
{
    int fd = open(path, O_RDONLY);
    CHECK(fd >= 0);
    CHECK(syscall(__NR_finit_module, fd, "", 0) == 0);
    close(fd);
    return 1;
}

static int node(const char *path, const char *name)
{
    char text[32] = {0};
    unsigned major, minor;
    int fd = open(path, O_RDONLY);
    CHECK(fd >= 0 && read(fd, text, sizeof(text) - 1) > 0);
    close(fd);
    CHECK(sscanf(text, "%u:%u", &major, &minor) == 2);
    return mknod(name, S_IFCHR | 0600, makedev(major, minor)) == 0;
}

static int configure(int fd, unsigned type, unsigned format, unsigned memory, unsigned *size)
{
    struct v4l2_format fmt = {.type = type};
    struct v4l2_pix_format_mplane *pix = &fmt.fmt.pix_mp;
    pix->width = WIDTH;
    pix->height = HEIGHT;
    pix->pixelformat = format;
    pix->field = V4L2_FIELD_NONE;
    CHECK(ioctl(fd, VIDIOC_S_FMT, &fmt) == 0);
    CHECK(pix->width == WIDTH && pix->height == HEIGHT && pix->num_planes == 1);
    CHECK(pix->pixelformat == format);
    if (format == V4L2_PIX_FMT_NV12)
        CHECK(pix->plane_fmt[0].bytesperline == WIDTH);
    *size = pix->plane_fmt[0].sizeimage;
    struct v4l2_requestbuffers buffers = {.type = type, .memory = memory, .count = 1};
    CHECK(ioctl(fd, VIDIOC_REQBUFS, &buffers) == 0 && buffers.count);
    if (format == V4L2_PIX_FMT_H264_SLICE)
        CHECK(buffers.capabilities & V4L2_BUF_CAP_SUPPORTS_REQUESTS);
    return 1;
}

static int controls(int fd, int request)
{
    // Match h264_frame.py, including the two IDR marking bits and implicit POC.
    struct v4l2_ctrl_h264_sps sps = {
        .profile_idc = 66, .level_idc = 30, .chroma_format_idc = 1,
        .pic_order_cnt_type = 2, .max_num_ref_frames = 1,
        .pic_width_in_mbs_minus1 = WIDTH / 16 - 1, .pic_height_in_map_units_minus1 = HEIGHT / 16 - 1,
        .flags = V4L2_H264_SPS_FLAG_FRAME_MBS_ONLY | V4L2_H264_SPS_FLAG_DIRECT_8X8_INFERENCE
    };
    struct v4l2_ctrl_h264_pps pps = {.flags = V4L2_H264_PPS_FLAG_DEBLOCKING_FILTER_CONTROL_PRESENT};
    struct v4l2_ctrl_h264_decode_params decode = {
        .nal_ref_idc = 3, .dec_ref_pic_marking_bit_size = 2, .flags = V4L2_H264_DECODE_PARAM_FLAG_IDR_PIC
    };
    struct v4l2_ctrl_h264_scaling_matrix matrix;
    memset(&matrix, 16, sizeof(matrix));
    struct v4l2_ext_control items[] = {
        {.id = V4L2_CID_STATELESS_H264_SPS, .size = sizeof(sps), .ptr = &sps},
        {.id = V4L2_CID_STATELESS_H264_PPS, .size = sizeof(pps), .ptr = &pps},
        {.id = V4L2_CID_STATELESS_H264_DECODE_PARAMS, .size = sizeof(decode), .ptr = &decode},
        {.id = V4L2_CID_STATELESS_H264_SCALING_MATRIX, .size = sizeof(matrix), .ptr = &matrix},
    };
    struct v4l2_ext_controls ctrls = {
        .which = V4L2_CTRL_WHICH_REQUEST_VAL, .request_fd = request,
        .count = sizeof(items) / sizeof(items[0]), .controls = items
    };
    CHECK(ioctl(fd, VIDIOC_S_EXT_CTRLS, &ctrls) == 0);
    return 1;
}

int video_ready(void)
{
    CHECK(load("/font.ko") && load("/v4l2-tpg.ko") && load("/visl.ko"));
    CHECK(node("/sys/bus/media/devices/media0/dev", "/dev/media0"));
    CHECK(node("/sys/class/video4linux/video0/dev", "/dev/video0"));
    CHECK(node("/sys/class/dma_heap/system/dev", "/dev/system_heap"));
    int media = open("/dev/media0", O_RDWR);
    int fd = open("/dev/video0", O_RDWR | O_NONBLOCK);
    int heap = open("/dev/system_heap", O_RDWR);
    CHECK(media >= 0 && fd >= 0 && heap >= 0);
    struct v4l2_capability cap;
    CHECK(ioctl(fd, VIDIOC_QUERYCAP, &cap) == 0 && !strcmp((char *)cap.driver, "visl"));
    CHECK(cap.device_caps & V4L2_CAP_VIDEO_M2M_MPLANE);
    unsigned output = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE, capture = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
    unsigned src_size, dst_size;
    CHECK(configure(fd, output, V4L2_PIX_FMT_H264_SLICE, V4L2_MEMORY_MMAP, &src_size));
    CHECK(configure(fd, capture, V4L2_PIX_FMT_NV12, V4L2_MEMORY_DMABUF, &dst_size));
    CHECK(dst_size == WIDTH * HEIGHT * 3 / 2);
    struct v4l2_control mode = {.id = V4L2_CID_STATELESS_H264_DECODE_MODE,
                                .value = V4L2_STATELESS_H264_DECODE_MODE_FRAME_BASED};
    struct v4l2_control start = {.id = V4L2_CID_STATELESS_H264_START_CODE,
                                 .value = V4L2_STATELESS_H264_START_CODE_ANNEX_B};
    CHECK(ioctl(fd, VIDIOC_S_CTRL, &mode) == 0 && ioctl(fd, VIDIOC_S_CTRL, &start) == 0);
    int request;
    CHECK(ioctl(media, MEDIA_IOC_REQUEST_ALLOC, &request) == 0);
    CHECK(controls(fd, request));
    struct v4l2_plane src_plane = {0};
    struct v4l2_buffer src = {.type = output, .memory = V4L2_MEMORY_MMAP,
                              .length = 1, .m.planes = &src_plane};
    CHECK(ioctl(fd, VIDIOC_QUERYBUF, &src) == 0 && src_plane.length >= src_size);
    void *in = mmap64(NULL, src_plane.length, PROT_READ | PROT_WRITE, MAP_SHARED, fd, src_plane.m.mem_offset);
    CHECK(in != MAP_FAILED);
    int stream = open("/idr.bin", O_RDONLY);
    struct stat st;
    CHECK(stream >= 0 && fstat(stream, &st) == 0 && st.st_size > 0 && st.st_size <= src_size);
    CHECK(read(stream, in, st.st_size) == st.st_size);
    close(stream);
    src_plane.bytesused = st.st_size;
    src.flags = V4L2_BUF_FLAG_REQUEST_FD;
    src.request_fd = request;
    src.timestamp.tv_usec = 123456;
    CHECK(ioctl(fd, VIDIOC_QBUF, &src) == 0);
    struct dma_heap_allocation_data alloc = {.len = dst_size, .fd_flags = O_RDWR | O_CLOEXEC};
    CHECK(ioctl(heap, DMA_HEAP_IOCTL_ALLOC, &alloc) == 0);
    close(heap);
    struct v4l2_plane dst_plane = {.length = dst_size, .m.fd = alloc.fd};
    struct v4l2_buffer dst = {.type = capture, .memory = V4L2_MEMORY_DMABUF,
                              .length = 1, .m.planes = &dst_plane};
    CHECK(ioctl(fd, VIDIOC_QBUF, &dst) == 0);
    CHECK(ioctl(fd, VIDIOC_STREAMON, &capture) == 0 && ioctl(fd, VIDIOC_STREAMON, &output) == 0);
    CHECK(ioctl(request, MEDIA_REQUEST_IOC_QUEUE) == 0);
    struct pollfd wait = {.fd = request, .events = POLLPRI};
    CHECK(poll(&wait, 1, 5000) == 1 && (wait.revents & POLLPRI));
    CHECK(ioctl(fd, VIDIOC_DQBUF, &dst) == 0 && !(dst.flags & V4L2_BUF_FLAG_ERROR));
    CHECK(ioctl(fd, VIDIOC_DQBUF, &src) == 0 && !(src.flags & V4L2_BUF_FLAG_ERROR));
    CHECK(dst_plane.bytesused == dst_size && dst.timestamp.tv_usec == 123456);
    CHECK(ioctl(request, MEDIA_REQUEST_IOC_REINIT) == 0);
    CHECK(ioctl(fd, VIDIOC_STREAMOFF, &output) == 0 && ioctl(fd, VIDIOC_STREAMOFF, &capture) == 0);
    munmap(in, src_plane.length);
    close(request);
    close(fd);
    close(media);

    const unsigned char *data = mmap(NULL, dst_size, PROT_READ, MAP_SHARED, alloc.fd, 0);
    CHECK(data != MAP_FAILED);
    struct dma_buf_sync sync = {.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ};
    CHECK(ioctl(alloc.fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
    unsigned y = 0, uv = 0;
    for (unsigned i = 0; i < WIDTH * HEIGHT; ++i)
        y += data[i] != 0;
    for (unsigned i = WIDTH * HEIGHT; i < dst_size; ++i)
        uv += data[i] != 0;
    CHECK(y && uv);
    sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
    CHECK(ioctl(alloc.fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
    munmap((void *)data, dst_size);
    close(alloc.fd);
    dprintf(1, "VISL H264 request and NV12 DMA-BUF capture verified\n");
    return 1;
}
