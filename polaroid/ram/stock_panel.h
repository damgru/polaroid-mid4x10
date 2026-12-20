// Memory-only 16:9 video on the 1024x600 panel, XRGB8888 little endian.
#include <libyuv/convert_argb.h>
#include <libyuv/scale.h>

enum { W = 1024, H = 576, BORDER = 12, AREA = W * H };
static uint8_t scaled[AREA * 3 / 2];
static uint8_t panel[H + 2 * BORDER][W][4];

static int render(void)
{
    uint8_t *u = scaled + AREA, *v = u + AREA / 4;
    if (I420Scale(pixels, WIDTH, pixels + LUMA, WIDTH / 2, pixels + LUMA * 5 / 4,
                  WIDTH / 2, WIDTH, HEIGHT, scaled, W, u, W / 2, v, W / 2, W, H, kFilterBilinear))
        return 0;
    return !I420ToARGB(scaled, W, u, W / 2, v, W / 2, &panel[BORDER][0][0], W * 4, W, H);
}

// Scalar bilinear reference at libyuv's 16.16 sampling positions. Round
// once, allowing small differences from the two integer filter passes.
static unsigned position(unsigned index, unsigned src, unsigned dst)
{
    if (src < dst)
        return index * (((src - 1) * 65536 - 1) / (dst - 1));
    unsigned step = src * 65536 / dst;
    return index * step + step / 2 - 32768;
}

static int sample(const uint8_t *p, unsigned x, unsigned y, unsigned div)
{
    unsigned width = WIDTH / div, height = HEIGHT / div;
    unsigned fx = position(x / div, width, W / div);
    unsigned fy = position(y / div, height, H / div);
    unsigned ix = fx >> 16, iy = fy >> 16;
    unsigned nx = ix + (ix + 1 < width), ny = iy + (iy + 1 < height);
    unsigned a = (fx >> 8) & 255, b = (fy >> 8) & 255;
    unsigned top = p[iy * width + ix] * (256 - a) + p[iy * width + nx] * a;
    unsigned bottom = p[ny * width + ix] * (256 - a) + p[ny * width + nx] * a;
    return (top * (256 - b) + bottom * b + 32768) >> 16;
}

static int near_channel(int actual, int value)
{
    int expected = (value + 128) >> 8;
    expected = expected < 0 ? 0 : expected > 255 ? 255 : expected;
    return abs(actual - expected) <= 6;
}

static int check_panel(unsigned frame)
{
    // Shift the sample lattice each frame, retaining all four corners.
    for (unsigned row = 0; row <= 10; ++row)
        for (unsigned col = 0; col <= 16; ++col) {
            unsigned x = !col ? 0 : col == 16 ? W - 1 : col * 63 + frame % 31;
            unsigned y = !row ? 0 : row == 10 ? H - 1 : row * 57 + frame % 43;
            int luma = 298 * (sample(pixels, x, y, 1) - 16);
            int u = sample(pixels + LUMA, x, y, 2) - 128;
            int v = sample(pixels + LUMA * 5 / 4, x, y, 2) - 128;
            const uint8_t *rgb = panel[y + BORDER][x];
            if (!near_channel(rgb[0], luma + 516 * u) ||
                !near_channel(rgb[1], luma - 100 * u - 208 * v) ||
                !near_channel(rgb[2], luma + 409 * v) || rgb[3] != 255)
                return 0;
        }
    for (unsigned y = 0; y < BORDER; ++y)
        for (unsigned x = 0; x < W; ++x)
            for (unsigned c = 0; c < 4; ++c)
                if (panel[y][x][c] || panel[y + BORDER + H][x][c])
                    return 0;
    return 1;
}
