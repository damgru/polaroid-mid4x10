#include <android/log.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <time.h>
#include <unistd.h>
#include "ble176.h"
#include "controller.h"

#define LOG(...) __android_log_print(ANDROID_LOG_INFO, "MID4X10VHCI", __VA_ARGS__)
#define CHECK(x) do { if (!(x)) { LOG("FAIL %s line %d errno=%d", #x, __LINE__, errno); return 1; } } while (0)
static int64_t now_ms(void)
{
    struct timespec time;
    if (clock_gettime(CLOCK_MONOTONIC, &time)) return -1;
    return (int64_t)time.tv_sec * 1000 + time.tv_nsec / 1000000;
}

int main(int argc, char **argv)
{
    int fixture = argc == 2 && !strcmp(argv[1], "--ble176");
    CHECK(argc == 1 || fixture);
    CHECK(getuid() == 1002);
    int fd = open("/dev/vhci", O_RDWR | O_CLOEXEC);
    CHECK(fd >= 0);
    uint8_t create[] = {0xff, 0}, index[4];
    CHECK(write(fd, create, 2) == 2 && read(fd, index, 4) == 4);
    CHECK(index[0] == 0xff && !index[1] && !index[2] && !index[3]);
    LOG("controller 0 created for framework");
    if (fixture) LOG("fixture=ble176 ready");
    struct ble176 scan = {0};
    struct controller state = {0};
    uint8_t cmd[260], reply[258];
    for (;;) {
        if (scan.due_ms) {
            // Give queued commands priority, including disables at the deadline.
            struct pollfd input = {.fd = fd, .events = POLLIN};
            int64_t now = now_ms();
            CHECK(now >= 0);
            int ret = poll(&input, 1, ble176_wait(&scan, now));
            if (ret < 0 && errno == EINTR) continue;
            CHECK(ret >= 0);
            if (!ret) {
                CHECK(state.le_scan == 1);
                size_t size = sizeof ble176_report;
                CHECK(TEMP_FAILURE_RETRY(write(fd, ble176_report, size)) == (ssize_t)size);
                LOG("ble176 report=MIDBLE176 bytes=%zu rssi=-48", size);
                scan.due_ms = 0;
                continue;
            }
            CHECK(input.revents & POLLIN);
        }
        ssize_t n = TEMP_FAILURE_RETRY(read(fd, cmd, sizeof cmd));
        CHECK(n > 0);
        size_t length = respond(&state, cmd, n, reply);
        CHECK(length > 0 && length <= sizeof reply);
        CHECK(TEMP_FAILURE_RETRY(write(fd, reply, length)) == (ssize_t)length);
        uint16_t opcode = cmd[1] | cmd[2] << 8;
        LOG("command=%04x status=%02x bytes=%zu", opcode, reply[6], length);
        if (fixture && !reply[6] && (opcode == 0x200c || opcode == 0x0c03)) {
            int64_t now = now_ms();
            CHECK(now >= 0);
            ble176_command(&scan, opcode, state.le_scan, now);
            if (opcode == 0x200c) LOG("ble176 scan=%u", state.le_scan);
        }
    }
}
