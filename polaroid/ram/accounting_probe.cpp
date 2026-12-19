// QEMU only. Read our own test buffer and process counters as Android shell.
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <unwindstack/Memory.h>

#define CHECK(x) do { if (!(x)) _exit(__LINE__); } while (0)

struct Io {
    unsigned long long chars, calls, bytes;
};

static Io io_stats() {
    FILE* file = fopen("/proc/self/io", "r");
    CHECK(file);
    Io stats{};
    char line[128];
    int fields = 0;
    while (fgets(line, sizeof(line), file)) {
        fields += sscanf(line, "wchar: %llu", &stats.chars) == 1;
        fields += sscanf(line, "syscw: %llu", &stats.calls) == 1;
        fields += sscanf(line, "write_bytes: %llu", &stats.bytes) == 1;
    }
    CHECK(!ferror(file) && !fclose(file) && fields == 3);
    return stats;
}

extern "C" void _start() {
    CHECK(getuid() == 2000);
    // Exercise libunwindstack's page splitting on an unaligned local buffer.
    alignas(4096) static unsigned char source[12288];
    static unsigned char copy[8192];
    for (size_t i = 0; i < sizeof(source); ++i)
        source[i] = static_cast<unsigned char>(i * 13 + (i >> 8));
    auto memory = unwindstack::Memory::CreateProcessMemory(getpid());
    CHECK(memory && memory->ReadFully(reinterpret_cast<uintptr_t>(source + 4013), copy, sizeof(copy)));
    CHECK(!memcmp(copy, source + 4013, sizeof(copy)));

    const char* path = "/data/local/tmp/mid4x10-io";
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL, 0600);
    CHECK(fd >= 0);
    Io before = io_stats();
    CHECK(write(fd, copy, sizeof(copy)) == sizeof(copy));
    CHECK(!fsync(fd) && !close(fd));
    Io after = io_stats();
    CHECK(after.calls > before.calls && after.chars >= before.chars + sizeof(copy));
    CHECK(after.bytes >= before.bytes + sizeof(copy));
    CHECK(!unlink(path));

    // ProcessCpuTracker reads CPU delay from the second schedstat field.
    usleep(10000);
    FILE* file = fopen("/proc/self/schedstat", "r");
    unsigned long long runtime, delay, slices;
    CHECK(file && fscanf(file, "%llu %llu %llu", &runtime, &delay, &slices) == 3);
    CHECK(!fclose(file) && runtime > 0 && slices > 0);
    _exit(0);
}
