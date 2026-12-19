#include "tone.h"
#include <assert.h>
#include <stdio.h>
int main(void)
{
    prepare_tones();
    int16_t samples[BLOCK_FRAMES][2] = {0};
    assert(!matches_tones(samples));
    assert(matches_tones(pattern));
    for (int k = 0; k < BLOCK_FRAMES; k++) {
        for (int i = 0; i < BLOCK_FRAMES; i++)
            for (int j = 0; j < 2; j++)
                samples[i][j] = pattern[(i + k) % BLOCK_FRAMES][j] / 100;
        assert(matches_tones(samples));
    }
    for (int i = 0; i < BLOCK_FRAMES; i++)
        for (int j = 0; j < 2; j++)
            samples[i][j] = pattern[i][1 - j];
    assert(!matches_tones(samples));
    for (int i = 0; i < BLOCK_FRAMES; i++)
        samples[i][1] = samples[i][0] = pattern[i][0];
    assert(!matches_tones(samples));
    for (int i = 0; i < BLOCK_FRAMES; i++)
        for (int j = 0; j < 2; j++)
            samples[i][j] = 2048 * sin(6.28318530718 * (j ? 660 : 440) * i / 44100);
    assert(!matches_tones(samples));
    puts("PASS all 441 phases -40 dB, reject silence, swapped channels, mono and 440/660 Hz");
}
