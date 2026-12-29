// QEMU user-mode ARMv7. Link independently generated scalar and NEON Mesa functions.
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

typedef void pack(uint8_t *, unsigned, const float *, unsigned, unsigned, unsigned);
extern pack scalar, neon;
enum { WIDTH = 1024, HEIGHT = 600, ROW = WIDTH * 4, SIZE = (ROW + 7) * HEIGHT + 16 };
static float src[SIZE];
static uint8_t a[SIZE], b[SIZE];

static void compare(unsigned width, unsigned height, unsigned offset)
{
    unsigned pitch = width * 4 + 7;
    unsigned bytes = pitch * height + 16;
    assert(bytes <= SIZE && offset < 8);
    memset(a, 0x55, bytes);
    memset(b, 0x55, bytes);
    scalar(a + offset, pitch, src + offset, 4 * (width * 4 + 3), width, height);
    neon(b + offset, pitch, src + offset, 4 * (width * 4 + 3), width, height);
    assert(!memcmp(a, b, bytes));
}

static double run(pack *fn)
{
    clock_t start = clock();
    for (int i = 0; i < 8; ++i)
        fn(a, ROW, src, ROW * sizeof(float), WIDTH, HEIGHT);
    return 1000. * (clock() - start) / CLOCKS_PER_SEC;
}

int main(void)
{
    // Mix normalized samples with arbitrary float bit patterns.
    uint32_t seed = 112;
    for (unsigned i = 0; i < SIZE; ++i) {
        seed = 1664525u * seed + 1013904223u;
        if (i % 7) src[i] = (seed % 65536) / 65535.f;
        else memcpy(&src[i], &seed, 4);
    }
    // Probe both sides of each half step, plus NaNs and infinities.
    for (int i = 0; i < 255; ++i) {
        float f = (i + .5f) / 255.f;
        uint32_t bits;
        memcpy(&bits, &f, 4);
        for (int j = -1; j <= 1; ++j) {
            uint32_t v = bits + j;
            memcpy(src + i * 3 + j + 1, &v, 4);
        }
    }
    const uint32_t special[] = {0, 0x80000000, 0x7f800000, 0xff800000,
                                0x7f800001, 0x7fc00000, 0xffc00001, 0x3f800000};
    memcpy(src + 768, special, sizeof special);
    for (int i = 0; i < 132; ++i) compare(i, 17, i % 8);
    const char *names[] = {"mixed", "zero", "one"};
    for (int kind = 0; kind < 3; ++kind) {
        if (kind) {
            for (unsigned j = 0; j < SIZE; ++j) src[j] = kind - 1;
        }
        compare(WIDTH, HEIGHT, 1);
        for (int i = 0; i < 4; ++i) {
            double first = run(i % 2 ? neon : scalar);
            double second = run(i % 2 ? scalar : neon);
            printf("%s scalar_ms=%.2f neon_ms=%.2f\n", names[kind],
                   i % 2 ? second : first, i % 2 ? first : second);
        }
    }
    puts("PASS scalar/NEON parity including row padding");
}
