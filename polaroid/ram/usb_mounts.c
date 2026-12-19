// QEMU-only toolbox domain. Check mounts without opening USB control files.
#include <stdio.h>
#include <string.h>
#include <unistd.h>

void _start(void)
{
    FILE *mounts = fopen("/proc/self/mounts", "re");
    if (!mounts)
        _exit(20);
    const char *paths[] = {"/dev/usb-ffs/adb", "/dev/usb-ffs/mtp", "/dev/usb-ffs/ptp"};
    char line[1024], path[128], type[32];
    unsigned seen = 0;
    while (fgets(line, sizeof(line), mounts)) {
        if (sscanf(line, "%*s %127s %31s", path, type) != 2 || strcmp(type, "functionfs"))
            continue;
        for (unsigned i = 0; i < 3; i++)
            if (!strcmp(path, paths[i]))
                seen |= 1U << i;
    }
    _exit(seen == 7 && !ferror(mounts) ? 0 : 21);
}
