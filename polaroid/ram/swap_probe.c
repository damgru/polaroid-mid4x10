// QEMU-only Android ARM process. Request page-out and check every word on return.
#include <linux/sysinfo.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/sysinfo.h>
#include <unistd.h>

enum { MIB = 1024 * 1024, SIZE = 8 * MIB };

static uint32_t pattern(unsigned i)
{
    // Repeating but non-constant data. Avoid zram's same-filled page shortcut.
    return (i / 1024) * 2654435761U ^ (i % 64) * 65537U;
}

static unsigned free_swap(void)
{
    struct sysinfo info;
    if (sysinfo(&info) != 0 || info.totalswap * info.mem_unit != 512 * MIB - 4096)
        _exit(10);
    return info.freeswap * info.mem_unit;
}

void _start(void)
{
    uint32_t *p = mmap(NULL, SIZE, PROT_READ | PROT_WRITE,
                       MAP_ANONYMOUS | MAP_PRIVATE, -1, 0);
    if (p == MAP_FAILED)
        _exit(11);
    for (unsigned i = 0; i < SIZE / sizeof(*p); ++i)
        p[i] = pattern(i);

    unsigned initial = free_swap();
    if (madvise(p, SIZE, MADV_PAGEOUT))
        _exit(12);
    for (unsigned n = 0; n < 100 && free_swap() + SIZE / 2 > initial; ++n)
        usleep(10000);
    if (free_swap() + SIZE / 2 > initial)
        _exit(13);

    struct rusage before, after;
    if (getrusage(RUSAGE_SELF, &before))
        _exit(14);
    for (unsigned i = 0; i < SIZE / sizeof(*p); ++i)
        if (p[i] != pattern(i))
            _exit(15);
    if (getrusage(RUSAGE_SELF, &after) || after.ru_majflt <= before.ru_majflt)
        _exit(16);
    _exit(0);
}
