// QEMU only. Read back the bounded JPEG generated from a dequeued CIF frame.
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <jpeglib.h>
#include "../android/MidCameraJpeg.h"

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "CIF JPEG failure line %d: %s\n", __LINE__, #test); goto out; \
} } while (0)

enum { WIDTH = 640, HEIGHT = 480, CAPACITY = 512 * 1024 };

struct decode_error {
    struct jpeg_error_mgr base;
    jmp_buf jump;
};

static void decode_failed(j_common_ptr jpeg)
{
    struct decode_error *error = (struct decode_error *)jpeg->err;
    dprintf(1, "CIF JPEG decode error %d\n", error->base.msg_code);
    longjmp(error->jump, 1);
}

static int decode(struct jpeg_decompress_struct *jpeg, const uint8_t *blob, size_t size,
                  const uint8_t *y, const uint8_t *uv, int is_422)
{
    struct decode_error error;
    jpeg->err = jpeg_std_error(&error.base);
    error.base.error_exit = decode_failed;
    if (setjmp(error.jump)) goto out;
    jpeg_create_decompress(jpeg);
    jpeg_mem_src(jpeg, blob, size);
    CHECK(jpeg_read_header(jpeg, TRUE) == JPEG_HEADER_OK);
    CHECK(jpeg->image_width == WIDTH && jpeg->image_height == HEIGHT);
    CHECK(jpeg->jpeg_color_space == JCS_YCbCr && jpeg->num_components == 3);
    const unsigned vertical = is_422 ? 1 : 2;
    JSAMPARRAY rows[3];
    for (unsigned c = 0; c < 3; ++c) {
        CHECK(jpeg->comp_info[c].h_samp_factor == (c ? 1 : 2));
        CHECK(jpeg->comp_info[c].v_samp_factor == (int)(c ? 1 : vertical));
    }
    jpeg->raw_data_out = TRUE;
    CHECK(jpeg_start_decompress(jpeg));
    for (unsigned c = 0; c < 3; ++c)
        rows[c] = jpeg->mem->alloc_sarray((j_common_ptr)jpeg, JPOOL_IMAGE,
                                          c ? WIDTH / 2 : WIDTH, c ? 8 : 8 * vertical);

    // Compare the native planes before chroma upsampling or RGB conversion.
    unsigned diff[3] = {0};
    for (unsigned top = 0; top < HEIGHT; top += 8 * vertical) {
        CHECK(jpeg_read_raw_data(jpeg, rows, 8 * vertical) == 8 * vertical);
        for (unsigned c = 0; c < 3; ++c) {
            for (unsigned r = 0; r < (c ? 8 : 8 * vertical); ++r) {
                const uint8_t *src = c ? uv + (top / vertical + r) * WIDTH + c - 1
                                       : y + (top + r) * WIDTH;
                for (unsigned x = 0; x < (c ? WIDTH / 2 : WIDTH); ++x)
                    diff[c] += abs(rows[c][r][x] - src[c ? 2 * x : x]);
            }
        }
    }
    CHECK(jpeg_finish_decompress(jpeg) && !error.base.num_warnings);
    for (unsigned c = 0; c < 3; ++c)
        CHECK(diff[c] < 4 * (WIDTH * HEIGHT / (c ? 2 * vertical : 1)));
    jpeg_destroy_decompress(jpeg);
    return 1;
out:
    jpeg_destroy_decompress(jpeg);
    return 0;
}

#ifdef CAMERA_GRALLOC
struct source_frame {
    const uint8_t *y, *uv;
    int is_422, quality;
};

extern int gralloc_camera_blob(int, size_t (*)(uint8_t *, size_t, void *), void *, uint8_t *);

static size_t encode_frame(uint8_t *dst, size_t capacity, void *opaque)
{
    const struct source_frame *src = opaque;
    return mid_camera_jpeg(src->y, WIDTH * HEIGHT, WIDTH,
                           src->uv, WIDTH * HEIGHT / (src->is_422 ? 1 : 2), WIDTH,
                           src->is_422, src->quality, dst, capacity);
}
#endif

int camera_jpeg_bytes(const uint8_t *y, const uint8_t *uv, int is_422, int quality)
{
    const size_t y_size = WIDTH * HEIGHT, uv_size = is_422 ? y_size : y_size / 2;
    struct jpeg_decompress_struct *jpeg = calloc(1, sizeof(*jpeg));
    uint8_t *blob = malloc(CAPACITY);
    uint8_t guard[96];
    uint32_t footer[2];
    int ok = 0;
    CHECK(blob && jpeg);
    memset(guard, 0xa5, sizeof(guard));
    CHECK(!mid_camera_jpeg(y, y_size, WIDTH, uv, uv_size, WIDTH, is_422, quality, guard + 16, 64));
    for (unsigned i = 0; i < 16; ++i)
        CHECK(guard[i] == 0xa5 && guard[80 + i] == 0xa5);

#ifdef CAMERA_GRALLOC
    struct source_frame frame = {y, uv, is_422, quality};
    int bytes = gralloc_camera_blob(CAPACITY, encode_frame, &frame, blob);
    CHECK(bytes > 0);
    size_t size = bytes;
#else
    size_t size = mid_camera_jpeg(y, y_size, WIDTH, uv, uv_size, WIDTH, is_422, quality, blob, CAPACITY);
#endif
    CHECK(size >= 4 && size <= CAPACITY - sizeof(footer));
    memcpy(footer, blob + CAPACITY - sizeof(footer), sizeof(footer));
    CHECK(footer[0] == 0xff && footer[1] == size);
    CHECK(blob[0] == 0xff && blob[1] == 0xd8 && blob[size - 2] == 0xff && blob[size - 1] == 0xd9);
    CHECK(decode(jpeg, blob, size, y, uv, is_422));
    ok = (int)size;
out:
    free(blob);
    free(jpeg);
    return ok;
}

int camera_jpeg_probe(const uint8_t *y, const uint8_t *uv, int is_422)
{
    return camera_jpeg_bytes(y, uv, is_422, 95) > 0;
}
