// QEMU-only shell UID. Access the upper view without any lower filesystem fd.
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) _exit(__LINE__); } while (0)
static unsigned char pattern[131101], result[sizeof(pattern)];

void _start(void)
{
    CHECK(getuid() == 2000);
    int fd;
    for (unsigned i = 0; (fd = open("/storage/emulated/0/mid4x10.bin", O_RDWR)) < 0; i++) {
        CHECK(errno == ENOENT && i < 500);
        usleep(10000);
    }
    for (unsigned i = 0; i < sizeof(pattern); i++)
        pattern[i] = (i * 13 + i / 256) & 255;
    struct stat st;
    CHECK(!fstat(fd, &st));
    if (st.st_size) {
        CHECK(st.st_size == sizeof(pattern));
        CHECK(pread(fd, result, sizeof(result), 0) == sizeof(result));
        CHECK(!memcmp(pattern, result, sizeof(pattern)));
        pattern[0] ^= 0xff;
    }
    CHECK(write(fd, pattern, sizeof(pattern)) == sizeof(pattern));
    CHECK(!fsync(fd));
    CHECK(pread(fd, result, sizeof(result), 0) == sizeof(result));
    CHECK(!memcmp(pattern, result, sizeof(pattern)));
    CHECK(!close(fd));
    _exit(0);
}
