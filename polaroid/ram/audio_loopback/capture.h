#pragma once

// A missing or short block breaks continuity. Never join matches across a gap.
struct detector {
    int blocks, gaps, streak, best, matched, first, last, tail;
};

static int observe(struct detector *d, int complete, int match)
{
    if (!complete) {
        d->streak = 0;
        d->gaps++;
        d->tail = 0;
        return 0;
    }
    d->blocks++;
    d->streak = match ? d->streak + 1 : 0;
    if (d->streak > d->best)
        d->best = d->streak;
    if (match) {
        if (!d->matched++)
            d->first = d->blocks;
        d->last = d->blocks;
        d->tail = 0;
    } else if (d->matched) {
        d->tail++;
    }
    // Keep draining ALSA for ten seconds after the last matching 10 ms block.
    // The host also checks the player actually exited before the receiver.
    return d->best >= 5 && d->tail >= 1000;
}
