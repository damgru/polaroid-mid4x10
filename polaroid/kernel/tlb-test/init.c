// Freestanding ARM EABI init for the diskless unmap test only.
#include "arm_io.h"

void _start(void)
{
    if (syscall5(20, 0, 0, 0, 0, 0) != 1)
        syscall5(1, 1, 0, 0, 0, 0);
    long fd = syscall5(5, (word)"/probe.ko", 0, 0, 0, 0);
    int ok = fd >= 0 && syscall5(379, fd, (word)"", 0, 0, 0) == 0;
    say(ok ? "MID4X10-unmap PASS\n" : "MID4X10-unmap FAIL\n");
    syscall5(88, 0xfee1dead, 672274793, 0x01234567, 0, 0);
    for (;;)
        syscall5(29, 0, 0, 0, 0, 0);
}
