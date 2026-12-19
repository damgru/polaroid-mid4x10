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
    assert(observe(&d, 1, 1));
    puts("PASS interrupted reads reset the detector, subsequent intact sequence passes");
}
