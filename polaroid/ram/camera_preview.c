// QEMU only. Two alternating scanout buffers and a separate VKMS writeback.
#include "camera_preview.h"
#include <drm/drm.h>
#include <libyuv/convert_argb.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <zlib.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "CIF preview failure line %d: %s\n", __LINE__, #test); return 0; \
} } while (0)

enum { W = 640, H = 480, PIXELS = PANEL_WIDTH * PANEL_HEIGHT, BYTES = PIXELS * 4 };
_Static_assert(PANEL_WIDTH == 1024 && PANEL_HEIGHT == 600, "unexpected VKMS mode");
struct surface {
    uint32_t id;
    uint32_t *pixels;
};
static struct surface front[2], output;
static int display = -1;
static uint32_t crtc_id;
static unsigned frames;
extern int atomic_camera(int, uint32_t, uint32_t, uint32_t);

static int create(struct surface *s)
{
    struct drm_mode_create_dumb buf = {.width = PANEL_WIDTH, .height = PANEL_HEIGHT, .bpp = 32};
    CHECK(!ioctl(display, DRM_IOCTL_MODE_CREATE_DUMB, &buf));
    CHECK(buf.pitch == PANEL_WIDTH * 4 && buf.size == BYTES);
    struct drm_mode_map_dumb map = {.handle = buf.handle};
    CHECK(!ioctl(display, DRM_IOCTL_MODE_MAP_DUMB, &map));
    s->pixels = mmap64(NULL, BYTES, PROT_READ | PROT_WRITE, MAP_SHARED, display, map.offset);
    CHECK(s->pixels != MAP_FAILED);
    memset(s->pixels, 0, BYTES);
    struct drm_mode_fb_cmd fb = {
        .width = PANEL_WIDTH, .height = PANEL_HEIGHT, .pitch = buf.pitch,
        .bpp = 32, .depth = 24, .handle = buf.handle
    };
    CHECK(!ioctl(display, DRM_IOCTL_MODE_ADDFB, &fb));
    s->id = fb.fb_id;
    return 1;
}

int camera_display_start(int fd, uint32_t crtc)
{
    display = fd;
    crtc_id = crtc;
    return create(&front[0]) && create(&front[1]) && create(&output);
}

int camera_show(const uint8_t *y, int pitch, const uint8_t *uv, int uv_pitch)
{
    CHECK(frames < 4 && pitch >= W && uv_pitch >= W);
    struct surface *frame = &front[frames % 2];
    uint32_t *center = frame->pixels + (PANEL_HEIGHT - H) / 2 * PANEL_WIDTH + (PANEL_WIDTH - W) / 2;
    CHECK(!NV12ToARGBMatrix(y, pitch, uv, uv_pitch, (uint8_t *)center, PANEL_WIDTH * 4,
                            &kYuvJPEGConstants, W, H));
    memset(output.pixels, 0xa5, BYTES);
    CHECK(atomic_camera(display, crtc_id, frame->id, output.id));
    unsigned changes = 0;
    for (unsigned i = 0; i < PIXELS; ++i) {
        uint32_t rgb = output.pixels[i] & 0xffffff;
        CHECK(rgb == (frame->pixels[i] & 0xffffff));
        if (rgb != (front[1 - frames % 2].pixels[i] & 0xffffff)) ++changes;
    }
    CHECK(changes > W * H / 4);
    ++frames;
    return 1;
}

#ifdef CAMERA_PREVIEW_PNG
static int send_capture(void)
{
    uint8_t *rgb = malloc(PIXELS * 3);
    uLongf len = compressBound(PIXELS * 3);
    uint8_t *data = malloc(len);
    CHECK(rgb && data);
    for (unsigned i = 0; i < PIXELS; ++i) {
        rgb[3*i] = output.pixels[i] >> 16;
        rgb[3*i + 1] = output.pixels[i] >> 8;
        rgb[3*i + 2] = output.pixels[i];
    }
    CHECK(compress2(data, &len, rgb, PIXELS * 3, 6) == Z_OK);
    free(rgb);
    const char digits[] = "0123456789abcdef";
    for (unsigned i = 0; i < len; i += 256) {
        char hex[513];
        unsigned n = len - i < 256 ? len - i : 256;
        for (unsigned j = 0; j < n; ++j) {
            hex[j*2] = digits[data[i+j] >> 4];
            hex[j*2+1] = digits[data[i+j] & 15];
        }
        hex[n*2] = 0;
        CHECK(dprintf(1, "CIF RGB %u %s\n", i, hex) > 0);
    }
    free(data);
    CHECK(dprintf(1, "CIF RGB end %lu\n", (unsigned long)len) > 0);
    return 1;
}
#endif

int camera_display_stop(void)
{
    CHECK(frames == 4);
#ifdef CAMERA_PREVIEW_PNG
    CHECK(send_capture());
#endif
    CHECK(!munmap(front[0].pixels, BYTES) && !munmap(front[1].pixels, BYTES));
    CHECK(!munmap(output.pixels, BYTES) && !close(display));
    dprintf(1, "CIF four VKMS preview writebacks verified\n");
    return 1;
}
