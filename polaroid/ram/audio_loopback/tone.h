#pragma once

#include <stdint.h>
#include <math.h>
#define BLOCK_FRAMES 441
#define SAMPLE_RATE 44100
static double cosine[2][BLOCK_FRAMES], sine[2][BLOCK_FRAMES];
static int16_t pattern[BLOCK_FRAMES][2];
static void prepare_tones(void)
{
    for (int i = 0; i < BLOCK_FRAMES; i++)
        for (int c = 0; c < 2; c++) {
            double angle = 6.283185307179586 * (c ? 17 : 11) * i / BLOCK_FRAMES;
            sine[c][i] = sin(angle);
            pattern[i][c] = 2048 * sine[c][i];
            cosine[c][i] = cos(angle);
        }
}
// Each 10 ms block spans 11 left and 17 right cycles. Require at least 85%
// of each channel’s energy in its own bin, independently of phase.
static inline int matches_tones(int16_t input[BLOCK_FRAMES][2])
{
    for (int c = 0; c < 2; c++) {
        double a = 0, b = 0, e = 0;
        for (int i = 0; i < BLOCK_FRAMES; i++) {
            double v = input[i][c];
            a += v * cosine[c][i];
            b += v * sine[c][i];
            e += v * v;
        }
        if (e < 4 * BLOCK_FRAMES || 2 * (a * a + b * b) < 0.85 * BLOCK_FRAMES * e)
            return 0;
    }
    return 1;
}
