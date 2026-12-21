// Diagnostic only. Never export samples or feed the system RNG.
#include <errno.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include "jitterentropy.h"

// Observe the stock shell's lock limit without relaxing library policy.
int __real_mlock(const void *, size_t);
int __wrap_mlock(const void *p, size_t n)
{
    int rc = __real_mlock(p, n);
    if (rc) {
        int error = errno;
        dprintf(1, "jitter mlock bytes=%zu errno=%d\n", n, error);
        errno = error;
    }
    return rc;
}

static unsigned int elapsed_ms(struct timespec start, struct timespec end)
{
    return (unsigned int)(((end.tv_sec - start.tv_sec) * 1000000000LL +
                           end.tv_nsec - start.tv_nsec) / 1000000);
}

void _start(void)
{
    const unsigned int flags = JENT_DISABLE_INTERNAL_TIMER | JENT_FORCE_FIPS | MEMORY_FLAGS;
    const unsigned int osr = 3;
    struct timespec start, ready, first, end;
    struct rand_data *collector;
    char sample[192]; // AOSP prng_seeder RAW_ENTROPY_SAMPLE_LEN
    unsigned int completed = 0;
    int rc;

    alarm(12);
    if (clock_gettime(CLOCK_MONOTONIC, &start))
        _exit(1);
    rc = jent_entropy_init_ex(osr, flags);
    if (rc) {
        dprintf(1, "jitter init error=%d\n", rc);
        _exit(2);
    }
    collector = jent_entropy_collector_alloc(osr, flags);
    if (!collector || clock_gettime(CLOCK_MONOTONIC, &ready))
        _exit(3);
    for (; completed < 2; ++completed) {
        rc = jent_read_entropy(collector, sample, sizeof(sample));
        for (size_t i = 0; i < sizeof(sample); ++i)
            ((volatile char *)sample)[i] = 0;
        if (rc != (int)sizeof(sample))
            break;
        if (!completed && clock_gettime(CLOCK_MONOTONIC, &first))
            _exit(4);
    }
    if (clock_gettime(CLOCK_MONOTONIC, &end))
        _exit(4);
    jent_entropy_collector_free(collector);
    if (completed != 2) {
        dprintf(1, "jitter read index=%u result=%d\n", completed, rc);
        _exit(5);
    }
    dprintf(1, "jitter init_ms=%u first_ms=%u second_ms=%u bytes=2x192\n",
            elapsed_ms(start, ready), elapsed_ms(ready, first), elapsed_ms(first, end));
    _exit(0);
}
