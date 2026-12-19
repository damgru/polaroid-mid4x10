#include <stdio.h>
#include <assert.h>
#include "sequence.h"
static Frame audio[120 * BLOCK_FRAMES];
static struct sequence measure(int shift, int scale)
{
    struct sequence s = {0};
    for (int k = 0; k < 112; k++) {
        Frame samples[BLOCK_FRAMES];
        for (int i = 0; i < BLOCK_FRAMES; i++)
            for (int c = 0; c < 2; c++)
                samples[i][c] = audio[k * BLOCK_FRAMES + i + shift][c] / scale;
        scan(&s, samples);
    }
    return s;
}
int main(void)
{
    prepare_tones();
    for (int i = 0; i < 100; ++i) {
        encode(audio + (i + 1) * BLOCK_FRAMES, i);
        assert(decode(audio + (i + 1) * BLOCK_FRAMES) == i);
    }
    for (int i = 0; i < 441; ++i) {
        struct sequence s = measure(i, i % 2 ? 100 : 1);
        assert(s.unique == 100 && !s.repeated && !s.spacing && !s.jumps);
    }
    Frame *p = audio + 42 * BLOCK_FRAMES + 30;
    memmove(p + 4096, p, (60 * BLOCK_FRAMES) * sizeof(Frame));
    struct sequence s = measure(246, 50);
    printf("ring copy unique=%d repeated=%d ring=%d jumps=%d spacing=%d\n", s.unique, s.repeated,
           s.ring, s.jumps, s.spacing);
    assert(s.unique == 100 && s.repeated >= 8 && s.ring == s.repeated && s.jumps);
    memset(audio, 0, sizeof audio);
    for (int i = 0; i < 100; ++i)
        if (i != 37)
            encode(audio + (i + 1) * BLOCK_FRAMES, i);
    s = measure(63, 1);
    assert(s.unique == 99 && !s.previous[37] && s.jumps == 1);
    for (int i = 0; i < 100; ++i)
        memcpy(audio + (i + 1) * BLOCK_FRAMES, pattern, sizeof pattern);
    s = measure(135, 1);
    assert(!s.unique && !s.repeated);
    puts("PASS all offsets, attenuation, ring duplicate, omission and untagged rejection");
}
