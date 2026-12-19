#pragma once

// A missing or short block breaks continuity. Never join matches across a gap.
struct detector {
    int blocks, gaps, streak, best;
};

static int observe(struct detector *d, int complete, int match)
{
    if (!complete) {
        d->streak = 0;
        d->gaps++;
        return 0;
    }
    d->blocks++;
    d->streak = match ? d->streak + 1 : 0;
    if (d->streak > d->best)
        d->best = d->streak;
    return d->streak >= 5;
}
