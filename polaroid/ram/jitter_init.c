// QEMU diagnostic. Called serially at initialization and each reseed.
#include "jitterentropy.h"

int mid4x10_sample(char *sample, size_t length) {
    unsigned flags = JENT_DISABLE_INTERNAL_TIMER | JENT_FORCE_FIPS | JENT_MAX_MEMSIZE_32kB;
    if (length != 192 || jent_entropy_init_ex(3, flags))
        return -1;
    struct rand_data *collector = jent_entropy_collector_alloc(3, flags);
    if (!collector)
        return -2;
    ssize_t n = jent_read_entropy(collector, sample, length);
    jent_entropy_collector_free(collector);
    return n == (ssize_t)length ? 0 : -3;
}
