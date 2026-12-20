#pragma once
#include <stdint.h>

enum {
    WIDTH = 640, HEIGHT = 480,
    VISIBLE = WIDTH * HEIGHT * 3 / 2
};

static int valid_tiles(const uint8_t *data, unsigned size, int planar)
{
    if (!data || size != VISIBLE)
        return 0;
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < WIDTH; ++x)
            if (data[y * WIDTH + x] != 16 + (y / 16 * 7 + x / 16 * 3) % 200)
                return 0;
    for (unsigned i = 0; i < WIDTH * HEIGHT / 4; ++i) {
        unsigned u = WIDTH * HEIGHT + (planar ? i : 2 * i);
        unsigned v = u + (planar ? WIDTH * HEIGHT / 4 : 1);
        if (data[u] != 80 || data[v] != 160)
            return 0;
    }
    return 1;
}
