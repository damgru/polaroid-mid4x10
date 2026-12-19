#include <stdio.h>
#include <assert.h>
#include "capture.h"

int main(void)
{
    struct detector d = {0};
    for (int i = 0; i < 4; i++)
        assert(!observe(&d, 1, 1));
    assert(!observe(&d, 0, 1));
    assert(d.streak == 0 && d.best == 4 && d.blocks == 4 && d.gaps == 1);
    assert(!observe(&d, 1, 1));
    assert(!observe(&d, 1, 0));
    for (int i = 0; i < 4; i++)
        assert(!observe(&d, 1, 1));
    assert(!observe(&d, 1, 1));
    assert(d.best == 5 && d.matched == 10);
    for (int i = 0; i < 999; ++i)
        assert(!observe(&d, 1, 0));
    assert(!observe(&d, 0, 0) && !d.tail);
    assert(!observe(&d, 1, 0));
    assert(!observe(&d, 1, 1) && !d.tail);
    for (int i = 0; i < 999; ++i)
        assert(!observe(&d, 1, 0));
    assert(observe(&d, 1, 0) && d.tail == 1000);
    d = (struct detector){0};
    for (int i = 0; i < 100; ++i)
        assert(!observe(&d, 1, 1));
    assert(d.matched == 100 && d.best == 100 && d.last - d.first + 1 == 100);
    for (int i = 0; i < 999; ++i)
        assert(!observe(&d, 1, 0));
    assert(observe(&d, 1, 0));
    puts("PASS full second measured and ten-second tail restarted on gap or new tone");
    puts("PASS interrupted reads reset the detector, subsequent intact sequence passes");
}
