// Diskless ARM guest. Check anonymous page discard in one shared address space.
#define _GNU_SOURCE
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/reboot.h>
#include <time.h>
#include <unistd.h>

#define CHECK(condition) do { if (!(condition)) { \
    puts("MID4X10-heap-test FAIL"); _exit(1); } } while (0)
#define CPUS 4
#define PAGE_BYTES 4096
#define LARGE 1024
static const unsigned sizes[] = {64, LARGE, LARGE, LARGE};
static volatile uint32_t *data;
static pthread_barrier_t barrier;

static void sync_threads(void)
{
    int rc = pthread_barrier_wait(&barrier);
    CHECK(rc == 0 || rc == PTHREAD_BARRIER_SERIAL_THREAD);
}

static uint64_t now_us(void)
{
    struct timespec ts;
    CHECK(clock_gettime(CLOCK_MONOTONIC, &ts) == 0);
    return (uint64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
}

static void *worker(void *arg)
{
    unsigned cpu = (uintptr_t)arg;
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(cpu, &set);
    CHECK(sched_setaffinity(0, sizeof(set), &set) == 0);
    for (unsigned run = 0; run < sizeof(sizes) / sizeof(sizes[0]); run++) {
        unsigned pages = sizes[run];
        uint32_t seed = 0x31260000U + (run << 12);
        uint64_t elapsed = 0;
        if (cpu == 0)
            for (unsigned i = 0; i < pages; i++)
                data[i * (PAGE_BYTES / sizeof(*data))] = seed ^ i;
        sync_threads();
        CHECK(sched_getcpu() == (int)cpu);
        for (unsigned i = 0; i < pages; i++)
            CHECK(data[i * (PAGE_BYTES / sizeof(*data))] == (seed ^ i));
        sync_threads();
        if (cpu == 0) {
            uint64_t start = now_us();
            CHECK(madvise((void *)data, pages * PAGE_BYTES, MADV_DONTNEED) == 0);
            elapsed = now_us() - start;
        }
        sync_threads();
        CHECK(sched_getcpu() == (int)cpu);
        for (unsigned i = 0; i < pages; i++)
            CHECK(data[i * (PAGE_BYTES / sizeof(*data))] == 0);
        sync_threads();
        if (cpu == 0)
            printf("MID4X10-heap-test run=%u pages=%u checked=4 us=%llu\n",
                   run, pages, (unsigned long long)elapsed);
    }
    return NULL;
}

int main(void)
{
    pthread_t threads[CPUS];
    if (getpid() != 1)
        return 1;
    setbuf(stdout, NULL);
    CHECK(sysconf(_SC_PAGESIZE) == PAGE_BYTES);
    data = mmap(NULL, LARGE * PAGE_BYTES, PROT_READ | PROT_WRITE,
                MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    CHECK(data != MAP_FAILED);
    CHECK(pthread_barrier_init(&barrier, NULL, CPUS) == 0);
    for (uintptr_t i = 0; i < CPUS; i++)
        CHECK(pthread_create(&threads[i], NULL, worker, (void *)i) == 0);
    for (unsigned i = 0; i < CPUS; i++)
        CHECK(pthread_join(threads[i], NULL) == 0);
    puts("MID4X10-heap-test PASS");
    reboot(RB_AUTOBOOT);
    return 1;
}
