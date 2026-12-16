// SOURCES: canvas.c canvas_blend.c font.c statusbar.c
// The charging bolt must stay a vector path. The 5-by-7 bitmap it replaced,
// scaled up to the icon's height, drew a staircase: its left edge could only
// sit at four column positions and it held each one for a seventh of the
// bolt's height. The polygon moves that edge every second or third row, so
// counting the rows where the leftmost bolt pixel shifts tells the two apart.
// Painted at a wide canvas, where the icon is large enough for the difference
// to exist at all.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "statusbar.h"

#define PALE 0xFF0000FFu   // a colour nothing else in the bar paints

int status_wifi_bars(const struct status *st) { return st->have_wifi ? 3 : 0; }

// A pixel the bolt owns: pale enough that the fill under it cannot be mistaken
// for one, whatever the supersampling averaged in at the edges.
static int is_bolt(uint32_t p) {
    unsigned r = (p >> 16) & 255, g = (p >> 8) & 255, b = p & 255;
    return b > 200 && r < 80 && g < 80;
}

int main(void) {
    int w = 4096, h = statusbar_height(w);
    struct statusbar_style sty = {
        .ink = 0xFFFFFFFFu, .dim = 0x66FFFFFFu, .pale = PALE,
        .charge = 0xFF34C759u, .low = 0xFFFF3B30u,
    };
    struct status st = { .have_batt = 1, .cap = 87, .have_wifi = 1, .plugged = 1 };
    struct canvas c = { .px = calloc((size_t)w * h, 4), .w = w, .h = h };
    assert(c.px);
    statusbar_paint(&c, &st, &sty);

    int rows = 0, steps = 0, prev_left = -1;
    for (int y = 0; y < h; y++) {
        int left = -1;
        for (int x = 0; x < w && left < 0; x++)
            if (is_bolt(c.px[y * w + x])) left = x;
        if (left < 0) continue;
        rows++;
        if (prev_left >= 0 && left != prev_left) steps++;
        prev_left = left;
    }
    // Measured at this width: the polygon shifts its edge 11 times over 37
    // rows, the bitmap 6 times over 40. Nine sits between the two.
    assert(rows > 30);
    assert(steps >= 9);

    // Unplugged there is no bolt at all, only the fill.
    st.plugged = 0;
    for (int i = 0; i < w * h; i++) c.px[i] = 0;
    statusbar_paint(&c, &st, &sty);
    for (int i = 0; i < w * h; i++) assert(!is_bolt(c.px[i]));

    free(c.px);
    printf("statusbar bolt ok (%d rows, %d edge steps)\n", rows, steps);
    return 0;
}
