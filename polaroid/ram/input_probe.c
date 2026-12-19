// QEMU only. Run against the Android 17 product's ARM32 Bionic.
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "Input failure line %d errno %d: %s\n", __LINE__, errno, #test); return 0; \
} } while (0)

#define IIO "/sys/bus/iio/devices/"
#define ACCEL IIO "iio:device0/"
#define CLOCK_PATH "/config/iio/triggers/hrtimer/rotation"

static int put(const char *path, const char *value)
{
    int fd = open(path, O_WRONLY);
    CHECK(fd >= 0);
    CHECK(write(fd, value, strlen(value)) == (ssize_t)strlen(value));
    return !close(fd);
}

static int get(const char *path, char *buf, size_t size)
{
    int fd = open(path, O_RDONLY);
    CHECK(fd >= 0);
    ssize_t n = read(fd, buf, size - 1);
    CHECK(n > 0);
    buf[n] = 0;
    return !close(fd);
}

static int ready(int fd)
{
    struct pollfd p = {fd, POLLIN, 0};
    return poll(&p, 1, 2000) == 1 && (p.revents & POLLIN);
}

static int buttons(void)
{
    const struct { const char *count; int code, value; } steps[] = {
        {"1", KEY_VOLUMEUP, 1}, {"1023", KEY_VOLUMEUP, 0},
        {"512", KEY_VOLUMEDOWN, 1}, {"1023", KEY_VOLUMEDOWN, 0},
        {"768", KEY_BACK, 1}, {"1023", KEY_BACK, 0},
        {"512", KEY_VOLUMEDOWN, 1}, {"-1", KEY_VOLUMEDOWN, 0},
    };
    CHECK(!mknod("/dev/keys", S_IFCHR | 0600, makedev(13, 64)));
    int fd = open("/dev/keys", O_RDONLY | O_NONBLOCK);
    CHECK(fd >= 0);
    for (unsigned i = 0; i < sizeof(steps) / sizeof(*steps); ++i) {
        struct input_event ev;
        CHECK(put("/sys/module/mid4x10_input_test/parameters/count", steps[i].count));
        CHECK(ready(fd) && read(fd, &ev, sizeof(ev)) == sizeof(ev));
        CHECK(ev.type == EV_KEY && ev.code == steps[i].code && ev.value == steps[i].value);
        CHECK(read(fd, &ev, sizeof(ev)) == sizeof(ev));
        CHECK(ev.type == EV_SYN && ev.code == SYN_REPORT);
    }
    close(fd);
    dprintf(1, "ADC evdev keys and error release verified\n");
    return 1;
}

static int motion(void)
{
    unsigned major_id, minor_id;
    char buf[64];
    CHECK(get(ACCEL "name", buf, sizeof(buf)) && !strcmp(buf, "stk8312\n"));
    CHECK(get(ACCEL "dev", buf, sizeof(buf)) && sscanf(buf, "%u:%u", &major_id, &minor_id) == 2);
    CHECK(!mknod("/dev/iio:device0", S_IFCHR | 0600, makedev(major_id, minor_id)));
    CHECK(!mkdir("/config", 0700));
    CHECK(!mount("configfs", "/config", "configfs", MS_NODEV | MS_NOSUID | MS_NOEXEC, NULL));
    CHECK(!mkdir(CLOCK_PATH, 0700));
    CHECK(put(IIO "trigger0/sampling_frequency", "50"));
    CHECK(put(ACCEL "trigger/current_trigger", "rotation"));
    CHECK(put(ACCEL "in_accel_sampling_frequency", "50"));
    CHECK(get(ACCEL "in_accel_scale", buf, sizeof(buf)) && !strcmp(buf, "0.461600\n"));
    CHECK(put(ACCEL "current_timestamp_clock", "boottime"));
    CHECK(put(ACCEL "scan_elements/in_accel_x_en", "1"));
    CHECK(put(ACCEL "scan_elements/in_accel_y_en", "1"));
    CHECK(put(ACCEL "scan_elements/in_accel_z_en", "1"));
    CHECK(put(ACCEL "scan_elements/in_timestamp_en", "1"));
    CHECK(put(ACCEL "buffer/length", "32"));
    int fd = open("/dev/iio:device0", O_RDONLY | O_NONBLOCK);
    CHECK(fd >= 0);
    CHECK(put(ACCEL "buffer/enable", "1"));
    int64_t previous = 0;
    for (int i = 0; i < 10; ++i) {
        struct { int8_t x, y, z, pad[5]; int64_t time; } scan;
        CHECK(ready(fd) && read(fd, &scan, sizeof(scan)) == sizeof(scan));
        CHECK(scan.x == -3 && scan.y == (i & 1 ? -5 : 5) && scan.z == 21);
        CHECK(scan.time > previous);
        previous = scan.time;
    }
    CHECK(put(ACCEL "buffer/enable", "0"));
    close(fd);
    CHECK(put(ACCEL "trigger/current_trigger", "none"));
    CHECK(!rmdir(CLOCK_PATH));
    dprintf(1, "STK8312 signed XYZ and boottime samples verified\n");
    return 1;
}

int input_ready(void)
{
    int fd = open("/mid4x10_input_test.ko", O_RDONLY);
    CHECK(fd >= 0 && !syscall(__NR_finit_module, fd, LADDER, 0));
    close(fd);
    return buttons() && motion();
}
