#include <android/log.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include "controller.h"

#define LOG(...) __android_log_print(ANDROID_LOG_INFO, "MID4X10VHCI", __VA_ARGS__)
#define CHECK(x) do { if (!(x)) { LOG("FAIL %s line %d errno=%d", #x, __LINE__, errno); return 1; } } while (0)
int main(void)
{
    CHECK(getuid() == 1002);
    int fd = open("/dev/vhci", O_RDWR | O_CLOEXEC);
    CHECK(fd >= 0);
    uint8_t create[] = {0xff, 0}, index[4];
    CHECK(write(fd, create, 2) == 2 && read(fd, index, 4) == 4);
    CHECK(index[0] == 0xff && !index[1] && !index[2] && !index[3]);
    LOG("controller 0 created for framework");
    struct controller state = {0};
    uint8_t cmd[260], reply[258];
    for (;;) {
        ssize_t n = TEMP_FAILURE_RETRY(read(fd, cmd, sizeof cmd));
        CHECK(n > 0);
        size_t length = respond(&state, cmd, n, reply);
        CHECK(length > 0 && length <= sizeof reply);
        CHECK(TEMP_FAILURE_RETRY(write(fd, reply, length)) == (ssize_t)length);
        LOG("command=%04x status=%02x bytes=%zu", cmd[1] | cmd[2] << 8, reply[6], length);
    }
}
