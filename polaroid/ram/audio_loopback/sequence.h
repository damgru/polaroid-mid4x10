#pragma once
#include <string.h>
#include "tone.h"

typedef int16_t Frame[2];
enum { PACKETS = 100, END_TAG = 398 };

// Sparse opposite-polarity impulses leave the two sine waves dominant.
// Slots are fixed in the transmitted signal, not in the ALSA read buffer.
static inline void pulse(Frame *p, int value)
{
    for (int i = 0; i < 3; i++) {
        p[i][0] += value;
        p[i][1] -= value;
        value = -value;
    }
}

static inline void encode(Frame *out, int id)
{
    memcpy(out, pattern, sizeof pattern);
    pulse(out + 1, 3200);
    for (int bit = 0; bit < 7; bit++) {
        int value = (id & (1 << bit)) ? 1050 : -1050;
        pulse(out + 9 + 5 * bit, value);
        pulse(out + END_TAG + 5 * bit, -value);
    }
}

// Second difference of L-R attenuates the smooth 1100/1700 Hz carriers.
static inline int signal_at(Frame *p)
{
    return (p[0][0] - p[0][1]) - 2 * (p[1][0] - p[1][1]) + (p[2][0] - p[2][1]);
}

static inline int decode(Frame *p)
{
    int marker = signal_at(p + 1);
    if (marker < 16 || signal_at(p) > -marker / 2 || signal_at(p + 2) > -marker / 2)
        return -1;
    int id = 0;
    for (int bit = 0; bit < 7; bit++) {
        int a = signal_at(p + 9 + 5 * bit);
        int b = signal_at(p + END_TAG + 5 * bit);
        if (a > 0)
            id |= 1 << bit;
        if (a < 0) {
            a = -a;
            b = -b;
        }
        if (a * 5 < marker || a * 2 > marker || -b * 5 < marker || -b * 2 > marker)
            return -1;
    }
    return id < PACKETS && matches_tones(p) ? id : -1;
}

struct sequence {
    Frame window[2 * BLOCK_FRAMES];
    int previous[PACKETS], unique, repeated, ring, jumps, spacing, last_id, last_frame, reads;
    int ids[256], positions[256];
};

static inline void scan(struct sequence *s, Frame *frames)
{
    memcpy(s->window + BLOCK_FRAMES, frames, sizeof pattern);
    if (s->reads) {
        for (int i = 0; i < BLOCK_FRAMES; i++) {
            int id = decode(s->window + i);
            if (id < 0)
                continue;
            int pos = (s->reads - 1) * BLOCK_FRAMES + i + 1;
            int count = s->unique + s->repeated;
            if (count < 256) {
                s->ids[count] = id;
                s->positions[count] = pos;
            }
            if (count) {
                s->jumps += id != s->last_id + 1;
                s->spacing += pos - s->last_frame != BLOCK_FRAMES;
            }
            if (s->previous[id]) {
                s->repeated++;
                s->ring += pos - s->previous[id] == 4096;
            } else {
                s->unique++;
            }
            s->previous[id] = s->last_frame = pos;
            s->last_id = id;
        }
    }
    memcpy(s->window, frames, sizeof pattern);
    s->reads++;
}
