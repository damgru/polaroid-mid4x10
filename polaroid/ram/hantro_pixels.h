#pragma once
#include <stdint.h>

enum {
    WIDTH = 640, HEIGHT = 480,
    VISIBLE = WIDTH * HEIGHT * 3 / 2
};

static inline int frame_tiles(const uint8_t *data, unsigned size, int planar, unsigned index)
{
    if (!data || size != VISIBLE || index > 1)
        return 0;
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < WIDTH; ++x)
            if (data[y * WIDTH + x] != 16 + (y / 16 * 7 + x / 16 * 3 + index * 100) % 200)
                return 0;
    for (unsigned i = 0; i < WIDTH * HEIGHT / 4; ++i) {
        unsigned u = WIDTH * HEIGHT + (planar ? i : 2 * i);
        unsigned v = u + (planar ? WIDTH * HEIGHT / 4 : 1);
        if (data[u] != 80 + index * 32 || data[v] != 160 + index * 32)
            return 0;
    }
    return 1;
}

static inline int valid_tiles(const uint8_t *data, unsigned size, int planar)
{
    return frame_tiles(data, size, planar, 0);
}
