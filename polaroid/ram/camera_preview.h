// QEMU-only consumer of a locked, reimported Android NV12 buffer.
#pragma once
#include <stdint.h>
typedef int (*preview_fn)(const uint8_t *, int, const uint8_t *, int);
int gralloc_camera_preview(const uint8_t *, const uint8_t *, unsigned, int, preview_fn);
int camera_show(const uint8_t *, int, const uint8_t *, int);
int camera_display_start(int fd, uint32_t crtc);
int camera_display_stop(void);
