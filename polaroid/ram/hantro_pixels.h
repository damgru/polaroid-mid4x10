#pragma once
#include <stdint.h>

enum {
    WIDTH = 640, HEIGHT = 480,
    VISIBLE = WIDTH * HEIGHT * 3 / 2
};

static inline int check_tiles(const uint8_t *data, unsigned size, int planar,
                              unsigned index, int predicted)
{
    if (!data || size != VISIBLE || index > 1)
        return 0;
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < WIDTH; ++x) {
            unsigned luma = 16 + (y / 16 * 7 + x / 16 * 3 + index * 100) % 200;
            if (predicted && x >= WIDTH - 16 && y >= HEIGHT - 16)
                luma = 222;
            if (data[y * WIDTH + x] != luma)
                return 0;
        }
    for (unsigned i = 0; i < WIDTH * HEIGHT / 4; ++i) {
        unsigned u = WIDTH * HEIGHT + (planar ? i : 2 * i);
        unsigned v = u + (planar ? WIDTH * HEIGHT / 4 : 1);
        int pcm = predicted && i % (WIDTH / 2) >= WIDTH / 2 - 8 && i / (WIDTH / 2) >= HEIGHT / 2 - 8;
        if (data[u] != (pcm ? 44 : 80 + index * 32) || data[v] != (pcm ? 208 : 160 + index * 32))
            return 0;
    }
    return 1;
}

static inline int frame_tiles(const uint8_t *data, unsigned size, int planar, unsigned index)
{
    return check_tiles(data, size, planar, index, 0);
}

static inline int valid_tiles(const uint8_t *data, unsigned size, int planar)
{
    return frame_tiles(data, size, planar, 0);
}
