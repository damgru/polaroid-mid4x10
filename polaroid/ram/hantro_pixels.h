#pragma once
#include <stdint.h>

enum {
    WIDTH = 640, HEIGHT = 480,
    VISIBLE = WIDTH * HEIGHT * 3 / 2
};

static inline int chain_planes(const uint8_t *data, const uint8_t *uv, int planar,
                              unsigned index, unsigned tiles)
{
    if (!data || !uv || index > 1 || tiles > 31)
        return 0;
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < WIDTH; ++x) {
            unsigned luma = 16 + (y / 16 * 7 + x / 16 * 3 + index * 100) % 200;
            if (x >= WIDTH - 16 * tiles && y >= HEIGHT - 16)
                luma = 222;
            if (data[y * WIDTH + x] != luma)
                return 0;
        }
    for (unsigned i = 0; i < WIDTH * HEIGHT / 4; ++i) {
        unsigned u = planar ? i : 2 * i;
        unsigned v = u + (planar ? WIDTH * HEIGHT / 4 : 1);
        int pcm = i % (WIDTH / 2) >= WIDTH / 2 - 8 * tiles && i / (WIDTH / 2) >= HEIGHT / 2 - 8;
        if (uv[u] != (pcm ? 44 : 80 + index * 32) || uv[v] != (pcm ? 208 : 160 + index * 32))
            return 0;
    }
    return 1;
}

static inline int chain_tiles(const uint8_t *data, unsigned size, int planar,
                              unsigned index, unsigned tiles)
{
    return data && size == VISIBLE &&
           chain_planes(data, data + WIDTH * HEIGHT, planar, index, tiles);
}

static inline int check_tiles(const uint8_t *data, unsigned size, int planar,
                              unsigned index, int predicted)
{
    return chain_tiles(data, size, planar, index, predicted != 0);
}

static inline int frame_tiles(const uint8_t *data, unsigned size, int planar, unsigned index)
{
    return check_tiles(data, size, planar, index, 0);
}

static inline int valid_tiles(const uint8_t *data, unsigned size, int planar)
{
    return frame_tiles(data, size, planar, 0);
}
