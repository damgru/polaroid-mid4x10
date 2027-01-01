// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <chrono>
#include <errno.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <log/log.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <system/graphics.h>
#include "MidCameraYuv.h"

// The session owns the fd and reserves three MMAP buffers before start().
// Serialize access and stop before closing the fd or changing its format.
class MidCameraCapture {
    static constexpr unsigned width = 640, height = 480;
    static constexpr unsigned sizes[] = {width * height, width * height / 2};
public:
    // Two active CIF slots plus the replacement the IRQ handler needs
    // before userspace can dequeue and return the just-completed frame.
    static constexpr unsigned count = 3;
private:
    static constexpr v4l2_buf_type type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
    void* maps[count][2] = {
        {MAP_FAILED, MAP_FAILED}, {MAP_FAILED, MAP_FAILED}, {MAP_FAILED, MAP_FAILED}
    };
    int owner = -1;
    bool healthy = true;

    static v4l2_buffer buffer(v4l2_plane* planes) {
        v4l2_buffer b{};
        b.type = type;
        b.memory = V4L2_MEMORY_MMAP;
        b.length = 2;
        b.m.planes = planes;
        return b;
    }

    bool fail(int fd, const char* stage, int code = 0) {
        healthy = false;
        ALOGE("V4L2 capture failed at %s (code=%d)", stage, code);
        stop(fd);
        return false;
    }

public:
    MidCameraCapture() = default;
    MidCameraCapture(const MidCameraCapture&) = delete;
    MidCameraCapture& operator=(const MidCameraCapture&) = delete;
    ~MidCameraCapture() { stop(owner); }

    bool reusable() const { return healthy && owner < 0; }

    bool start(int fd) {
        if (fd < 0) return false;
        if (owner >= 0) return owner == fd;
        owner = fd;
        for (unsigned i = 0; i < count; ++i) {
            v4l2_plane planes[2]{};
            auto b = buffer(planes);
            b.index = i;
            if (ioctl(fd, VIDIOC_QUERYBUF, &b)) return fail(fd, "QUERYBUF", errno);
            if (b.length != 2) return fail(fd, "plane count");
            for (unsigned j = 0; j < 2; ++j) {
                if (planes[j].length < sizes[j]) return fail(fd, "plane size");
                maps[i][j] = mmap64(nullptr, sizes[j], PROT_READ | PROT_WRITE,
                                    MAP_SHARED, fd, planes[j].m.mem_offset);
                if (maps[i][j] == MAP_FAILED) return fail(fd, "mmap", errno);
            }
            if (ioctl(fd, VIDIOC_QBUF, &b)) return fail(fd, "initial QBUF", errno);
        }
        auto mode = type;
        if (ioctl(fd, VIDIOC_STREAMON, &mode)) return fail(fd, "STREAMON", errno);
        return true;
    }

    bool next(int fd, const android_ycbcr* out, int64_t* timestamp, int cancelFd) {
        if (owner < 0 || fd != owner || !out || !timestamp) return false;
        using namespace std::chrono;
        pollfd events[] = {{fd, POLLIN, 0}, {cancelFd, POLLIN, 0}};
        const auto deadline = steady_clock::now() + seconds(2);
        for (;;) {
            auto left = ceil<milliseconds>(deadline - steady_clock::now()).count();
            if (left <= 0) return fail(fd, "frame deadline");
            int ready = poll(events, 2, static_cast<int>(left));
            if (ready < 0 && errno == EINTR) continue;
            // Cancellation wins even if a frame arrived. Only the session
            // drains the eventfd once the worker has stopped streaming.
            if (ready < 0) return fail(fd, "poll", errno);
            if (!ready) return fail(fd, "frame timeout");
            if (events[1].revents) {
                stop(fd);
                return false;
            }
            if (!(events[0].revents & POLLIN)) return fail(fd, "poll events", events[0].revents);
            break;
        }
        v4l2_plane planes[2]{};
        auto b = buffer(planes);
        if (ioctl(fd, VIDIOC_DQBUF, &b)) return fail(fd, "DQBUF", errno);
        if (b.index >= count || b.length != 2 ||
            (b.flags & V4L2_BUF_FLAG_ERROR) ||
            (b.flags & V4L2_BUF_FLAG_TIMESTAMP_MASK) != V4L2_BUF_FLAG_TIMESTAMP_MONOTONIC)
            return fail(fd, "buffer flags or layout");
        for (unsigned j = 0; j < 2; ++j)
            if (planes[j].data_offset || planes[j].bytesused != sizes[j]) return fail(fd, "plane payload");
        const int64_t ns = static_cast<int64_t>(b.timestamp.tv_sec) * 1000000000 +
                           b.timestamp.tv_usec * 1000;
        auto y = static_cast<const uint8_t*>(maps[b.index][0]);
        auto uv = static_cast<const uint8_t*>(maps[b.index][1]);
        if (ns <= 0 || !mid_camera_yuv(y, sizes[0], width, uv, sizes[1], width,
                                       width, height, 0, out)) return fail(fd, "timestamp or YUV");
        if (ioctl(fd, VIDIOC_QBUF, &b)) return fail(fd, "requeue", errno);
        *timestamp = ns;
        return true;
    }

    void stop(int fd) {
        if (owner < 0 || fd != owner) return;
        auto mode = type;
        // STREAMOFF returns queued buffers to the allocated pool. A later
        // start() maps and queues all three again before STREAMON.
        int status;
        do { status = ioctl(fd, VIDIOC_STREAMOFF, &mode); } while (status < 0 && errno == EINTR);
        if (status < 0) healthy = false;
        for (auto& pair : maps) {
            for (unsigned j = 0; j < 2; ++j) {
                if (pair[j] != MAP_FAILED) munmap(pair[j], sizes[j]);
                pair[j] = MAP_FAILED;
            }
        }
        owner = -1;
    }
};
