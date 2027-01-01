// ARM32 V4L2 request client. Default QEMU VISL and opt-in board builds
// have distinct device checks, allocation contracts and success markers.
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

#include "hantro_frame.h"
#ifdef HANTRO_LAB
#include "hantro_nodes.h"
#include "idr.h"
#else
#include "guest_module.h"
#endif

#ifdef VIDEO_PREDICT
enum { CAPTURES = 2 };
#else
enum { CAPTURES = 1 };
#endif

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
    unsigned count = type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE ? CAPTURES : 1;
    struct v4l2_requestbuffers buffers = {.type = type, .memory = memory, .count = count};
    CHECK(ioctl(fd, VIDIOC_REQBUFS, &buffers) == 0 && buffers.count >= count);
    if (format == V4L2_PIX_FMT_H264_SLICE)
        CHECK(buffers.capabilities & V4L2_BUF_CAP_SUPPORTS_REQUESTS);
    return 1;
}

static int controls(int fd, int request, unsigned index)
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
        .idr_pic_id = index, .nal_ref_idc = 3, .dec_ref_pic_marking_bit_size = 2, .flags = V4L2_H264_DECODE_PARAM_FLAG_IDR_PIC
    };
#ifdef VIDEO_PREDICT
    if (index) {
        // FrameNum wraps every 16 pictures. POC type 2 continues across the wrap.
        unsigned previous = index - 1;
        unsigned frame_num = index % 16;
        decode = (struct v4l2_ctrl_h264_decode_params) {
            .nal_ref_idc = 2, .frame_num = frame_num, .dec_ref_pic_marking_bit_size = 1,
            .top_field_order_cnt = index * 2, .bottom_field_order_cnt = index * 2,
            .flags = V4L2_H264_DECODE_PARAM_FLAG_PFRAME,
            .dpb[0] = {
                .reference_ts = (123456ULL + previous * 40000) * 1000,
                .frame_num = previous % 16,
                .pic_num = frame_num - 1,  // short-term PicNum is -1 at wrap
                .top_field_order_cnt = previous * 2, .bottom_field_order_cnt = previous * 2,
                .fields = V4L2_H264_FRAME_REF,
                .flags = V4L2_H264_DPB_ENTRY_FLAG_VALID | V4L2_H264_DPB_ENTRY_FLAG_ACTIVE
            }
        };
    }
#endif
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

static int decode_frame(int fd, int request, int dma, unsigned dst_size,
                        struct v4l2_buffer *src, unsigned index)
{
    unsigned output = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE, capture = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
    CHECK(controls(fd, request, index));
    int timestamp = 123456 + index * 40000;
    src->flags = V4L2_BUF_FLAG_REQUEST_FD;
    src->request_fd = request;
    src->timestamp.tv_sec = timestamp / 1000000;
    src->timestamp.tv_usec = timestamp % 1000000;
    CHECK(ioctl(fd, VIDIOC_QBUF, src) == 0);
    struct v4l2_plane dst_plane = {.length = HANTRO_CAPTURE, .m.fd = dma};
    struct v4l2_buffer dst = {.type = capture, .memory = V4L2_MEMORY_DMABUF,
                              .length = 1, .m.planes = &dst_plane};
#ifdef VIDEO_PREDICT
    dst.index = index % 2;
#endif
    unsigned slot = dst.index;
    CHECK(ioctl(fd, VIDIOC_QBUF, &dst) == 0);
    if (!index)
        CHECK(ioctl(fd, VIDIOC_STREAMON, &capture) == 0 && ioctl(fd, VIDIOC_STREAMON, &output) == 0);
    CHECK(ioctl(request, MEDIA_REQUEST_IOC_QUEUE) == 0);
    struct pollfd wait = {.fd = request, .events = POLLPRI};
    CHECK(poll(&wait, 1, 5000) == 1 && (wait.revents & POLLPRI));
    CHECK(ioctl(fd, VIDIOC_DQBUF, &dst) == 0 && !(dst.flags & V4L2_BUF_FLAG_ERROR));
    CHECK(ioctl(fd, VIDIOC_DQBUF, src) == 0 && !(src->flags & V4L2_BUF_FLAG_ERROR));
    CHECK(dst.index == slot);
    CHECK(dst_plane.bytesused == dst_size && dst_plane.data_offset == 0);
    CHECK(dst.timestamp.tv_sec == timestamp / 1000000 && dst.timestamp.tv_usec == timestamp % 1000000);
    CHECK(ioctl(request, MEDIA_REQUEST_IOC_REINIT) == 0);
    return 1;
}

int video_ready(void)
{
#ifdef HANTRO_LAB
    int media = -1, fd = -1;
    CHECK(decoder_nodes(&media, &fd));
    int heap = open("/dev/dma_heap/system", O_RDWR | O_CLOEXEC);
#else
    CHECK(load("/font.ko") && load("/v4l2-tpg.ko") && load("/visl.ko"));
    CHECK(node("/sys/bus/media/devices/media0/dev", "/dev/media0"));
    CHECK(node("/sys/class/video4linux/video0/dev", "/dev/video0"));
    CHECK(node("/sys/class/dma_heap/system/dev", "/dev/system_heap"));
    int media = open("/dev/media0", O_RDWR);
    int fd = open("/dev/video0", O_RDWR | O_NONBLOCK);
    int heap = open("/dev/system_heap", O_RDWR);
#endif
    CHECK(media >= 0 && fd >= 0 && heap >= 0);
    struct v4l2_capability cap;
    struct media_device_info info = {0};
    CHECK(ioctl(media, MEDIA_IOC_DEVICE_INFO, &info) == 0);
    CHECK(ioctl(fd, VIDIOC_QUERYCAP, &cap) == 0);
#ifdef HANTRO_LAB
    CHECK(board_decoder(&info, &cap));
#else
    CHECK(!board_decoder(&info, &cap) && !strcmp((char *)cap.driver, "visl"));
#endif
    CHECK(cap.device_caps & V4L2_CAP_STREAMING);
    CHECK(cap.device_caps & V4L2_CAP_VIDEO_M2M_MPLANE);
    unsigned output = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE, capture = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
    unsigned src_size, dst_size;
    CHECK(configure(fd, output, V4L2_PIX_FMT_H264_SLICE, V4L2_MEMORY_MMAP, &src_size));
    CHECK(configure(fd, capture, V4L2_PIX_FMT_NV12, V4L2_MEMORY_DMABUF, &dst_size));
#ifdef HANTRO_LAB
    CHECK(dst_size == HANTRO_CAPTURE);
#else
    CHECK(dst_size == VISIBLE);
#endif
    struct v4l2_control mode = {.id = V4L2_CID_STATELESS_H264_DECODE_MODE,
                                .value = V4L2_STATELESS_H264_DECODE_MODE_FRAME_BASED};
    struct v4l2_control start = {.id = V4L2_CID_STATELESS_H264_START_CODE,
                                 .value = V4L2_STATELESS_H264_START_CODE_ANNEX_B};
    CHECK(ioctl(fd, VIDIOC_S_CTRL, &mode) == 0 && ioctl(fd, VIDIOC_S_CTRL, &start) == 0);
    int request;
    CHECK(ioctl(media, MEDIA_IOC_REQUEST_ALLOC, &request) == 0);
    struct v4l2_plane src_plane = {0};
    struct v4l2_buffer src = {.type = output, .memory = V4L2_MEMORY_MMAP,
                              .length = 1, .m.planes = &src_plane};
    CHECK(ioctl(fd, VIDIOC_QUERYBUF, &src) == 0 && src_plane.length >= src_size);
    void *in = mmap64(NULL, src_plane.length, PROT_READ | PROT_WRITE, MAP_SHARED, fd, src_plane.m.mem_offset);
    CHECK(in != MAP_FAILED);
    // Exercise the full board allocation in QEMU even though VISL only
    // returns the visible payload. The extra bytes are never image data.
    int captures[CAPTURES];
    for (unsigned i = 0; i < CAPTURES; ++i) {
        struct dma_heap_allocation_data alloc = {.len = HANTRO_CAPTURE, .fd_flags = O_RDWR | O_CLOEXEC};
        CHECK(ioctl(heap, DMA_HEAP_IOCTL_ALLOC, &alloc) == 0);
        captures[i] = alloc.fd;
    }
    close(heap);
#ifdef VIDEO_CHAIN
    const unsigned frames = 32;
#elif defined(VIDEO_PAIR) || defined(VIDEO_PREDICT)
    const unsigned frames = 2;
#else
    const unsigned frames = 1;
#endif
#ifdef HANTRO_LAB
    _Static_assert(sizeof(offsets) / sizeof(offsets[0]) == frames + 1, "frame offsets");
#endif
    for (unsigned index = 0; index < frames; ++index) {
#ifdef HANTRO_LAB
        unsigned bytes = offsets[index + 1] - offsets[index];
        CHECK(bytes > 0 && bytes <= src_size);
        memcpy(in, idr + offsets[index], bytes);
        src_plane.bytesused = bytes;
#else
#ifdef VIDEO_CHAIN
        char path[24];
        snprintf(path, sizeof(path), "/frame-%u.bin", index);
        int stream = open(path, O_RDONLY);
#else
        int stream = open(index ? "/idr-next.bin" : "/idr.bin", O_RDONLY);
#endif
        struct stat st;
        CHECK(stream >= 0 && fstat(stream, &st) == 0 && st.st_size > 0 && st.st_size <= src_size);
        CHECK(read(stream, in, st.st_size) == st.st_size);
        close(stream);
        src_plane.bytesused = st.st_size;
#endif
        int dma = captures[index % CAPTURES];
        src_plane.data_offset = 0;
        CHECK(decode_frame(fd, request, dma, dst_size, &src, index));
        // The last capture must remain readable after closing the decoder.
        if (index + 1 == frames) {
            CHECK(ioctl(fd, VIDIOC_STREAMOFF, &output) == 0 && ioctl(fd, VIDIOC_STREAMOFF, &capture) == 0);
            munmap(in, src_plane.length);
            close(request);
            close(fd);
            close(media);
        }
        const unsigned char *data = mmap(NULL, HANTRO_CAPTURE, PROT_READ, MAP_SHARED, dma, 0);
        CHECK(data != MAP_FAILED);
        struct dma_buf_sync sync = {.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ};
        CHECK(ioctl(dma, DMA_BUF_IOCTL_SYNC, &sync) == 0);
#ifdef VIDEO_CHAIN
        int valid = decoded_chain(data, HANTRO_CAPTURE, index);
#elif defined(VIDEO_PREDICT)
        int valid = index ? decoded_predicted(data, HANTRO_CAPTURE) : decoded_idr(data, HANTRO_CAPTURE);
#else
        int valid = decoded_frame(data, HANTRO_CAPTURE, index);
#endif
#ifndef HANTRO_LAB
        // VISL must not satisfy the board's pixel oracle.
        unsigned y = 0, uv = 0;
        for (unsigned i = 0; i < WIDTH * HEIGHT; ++i)
            y += data[i] != 0;
        for (unsigned i = WIDTH * HEIGHT; i < dst_size; ++i)
            uv += data[i] != 0;
        valid = !valid && y && uv;
#endif
        sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
        CHECK(ioctl(dma, DMA_BUF_IOCTL_SYNC, &sync) == 0);
        munmap((void *)data, HANTRO_CAPTURE);
        CHECK(valid);
    }
    for (unsigned i = 0; i < CAPTURES; ++i)
        close(captures[i]);
#ifdef HANTRO_LAB
#ifdef VIDEO_CHAIN
    dprintf(1, "RK3126 Hantro H264 chain: 32 NV12 pictures verified\n");
#elif defined(VIDEO_PREDICT)
    dprintf(1, "RK3126 Hantro H264 referenced P picture verified\n");
#elif defined(VIDEO_PAIR)
    dprintf(1, "RK3126 Hantro H264 pair: two NV12 frames verified in one DMA-BUF\n");
#endif
    dprintf(1, "RK3126 Hantro H264 IDR: 460800 NV12 bytes verified\n");
#else
#ifdef VIDEO_CHAIN
    dprintf(1, "VISL completed 32 H264 requests in two capture slots\n");
#elif defined(VIDEO_PREDICT)
    dprintf(1, "VISL accepted H264 reference and distinct capture slots\n");
#elif defined(VIDEO_PAIR)
    dprintf(1, "VISL reused one request and DMA-BUF for two timestamps\n");
#endif
    dprintf(1, "VISL H264 request and NV12 DMA-BUF capture verified\n");
#endif
    return 1;
}

#ifdef HANTRO_LAB
void _start(void)
{
    _exit(video_ready() ? 0 : 6);
}
#endif
