// QEMU only. Run against the Android 17 product's ARM32 Bionic.
#include <dirent.h>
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
#ifdef ADC_WINDOW_TEST
        // Every adjacent pair straddles the stock abs(raw - nominal) < 70 window.
        {"70", KEY_VOLUMEUP, 1}, {"71", KEY_VOLUMEUP, 0},
        {"443", KEY_VOLUMEDOWN, 1}, {"442", KEY_VOLUMEDOWN, 0},
        {"581", KEY_VOLUMEDOWN, 1}, {"582", KEY_VOLUMEDOWN, 0},
        {"699", KEY_BACK, 1}, {"698", KEY_BACK, 0},
        {"837", KEY_BACK, 1}, {"838", KEY_BACK, 0},
#endif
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
#ifdef ADC_WINDOW_TEST
    dprintf(1, "ADC five stock window edges verified\n");
#endif
    dprintf(1, "ADC evdev keys and error release verified\n");
    return 1;
}

#ifdef POWER_KEY_TEST
static int power_key(void)
{
    int module = open("/gpio-pl061.ko", O_RDONLY);
    CHECK(module >= 0 && !syscall(__NR_finit_module, module, "", 0));
    close(module);
    CHECK(!mknod("/dev/powerkey", S_IFCHR | 0600, makedev(13, 65)));
    int fd = -1;
    for (int i = 0; i < 40; ++i) {
        fd = open("/dev/powerkey", O_RDONLY | O_NONBLOCK);
        if (fd >= 0) break;
        usleep(50000);
    }
    CHECK(fd >= 0);
    struct input_event ev;
    CHECK(read(fd, &ev, sizeof(ev)) == -1 && errno == EAGAIN);
    dprintf(1, "MID4X10-power-key-ready\n");
    const struct { unsigned short type, code; int value; } expected[] = {
        {EV_KEY, KEY_POWER, 1}, {EV_SYN, SYN_REPORT, 0},
        {EV_KEY, KEY_POWER, 0}, {EV_SYN, SYN_REPORT, 0},
    };
    for (unsigned i = 0; i < sizeof(expected) / sizeof(*expected); ++i) {
        CHECK(ready(fd));
        CHECK(read(fd, &ev, sizeof(ev)) == sizeof(ev));
        CHECK(ev.type == expected[i].type && ev.code == expected[i].code &&
              ev.value == expected[i].value);
    }
    struct pollfd p = {fd, POLLIN, 0};
    CHECK(poll(&p, 1, 100) == 0);
    close(fd);
    dprintf(1, "MID4X10-power-key-pass\n");
    return 1;
}
#endif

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

#ifdef POWER_TEST
#define PARAM "/sys/module/mid4x10_power_test/parameters/"
#define PS "/sys/class/power_supply/"
#define EXPECT(path, expected) CHECK(get(path, buf, sizeof(buf)) && !strcmp(buf, expected "\n"))

static int missing(const char *path, int error)
{
    char buf[64];
    int fd = open(path, O_RDONLY);
    CHECK(fd >= 0);
    CHECK(read(fd, buf, sizeof(buf)) == -1 && errno == error);
    return !close(fd);
}

static int wakeup_stats(const char *supply)
{
    char root[192], path[256], buf[64];
    snprintf(root, sizeof(root), "/sys/devices/platform/power-monitor/power_supply/%s", supply);
    DIR *dir = opendir(root);
    CHECK(dir);
    unsigned found = 0;
    struct dirent *entry;
    while ((entry = readdir(dir))) {
        if (strncmp(entry->d_name, "wakeup", 6)) continue;
        const char *id = entry->d_name + 6;
        CHECK(*id && strspn(id, "0123456789") == strlen(id));
        CHECK(snprintf(path, sizeof(path), "%s/%s/wakeup_count", root, entry->d_name) < (int)sizeof(path));
        CHECK(get(path, buf, sizeof(buf)));
        size_t digits = strspn(buf, "0123456789");
        CHECK(digits && !strcmp(buf + digits, "\n"));
        ++found;
    }
    CHECK(!closedir(dir) && found == 1);
    return 1;
}

static int power(void)
{
    char buf[256];
    const char *modules[] = {"/mid4x10_power.ko", "/mid4x10_power_test.ko"};
    for (unsigned i = 0; i < 2; ++i) {
        int fd = open(modules[i], O_RDONLY);
        CHECK(fd >= 0 && !syscall(__NR_finit_module, fd, "", 0));
        close(fd);
    }
    CHECK(wakeup_stats("battery") && wakeup_stats("ac") && wakeup_stats("usb"));
    dprintf(1, "AXP192 wakeup counters verified for battery, ac and usb\n");
    EXPECT(PS "battery/type", "Battery");
    EXPECT(PS "usb/type", "USB");
    EXPECT(PS "ac/type", "Mains");
    EXPECT(PS "battery/technology", "Li-ion");
    EXPECT(PS "battery/status", "Charging");
    EXPECT(PS "battery/current_now", "434000");
    EXPECT(PS "battery/voltage_now", "4127200");
    EXPECT(PS "battery/capacity", "97");
    EXPECT(PS "ac/online", "1");
    EXPECT(PS "usb/online", "1");
    CHECK(put(PARAM "scenario", "1"));
    EXPECT(PS "battery/status", "Discharging");
    EXPECT(PS "battery/current_now", "-511500");
    EXPECT(PS "battery/voltage_now", "3696000");
    EXPECT(PS "battery/capacity", "16");
    EXPECT(PS "ac/online", "0");
    EXPECT(PS "usb/online", "0");
    CHECK(put(PARAM "scenario", "2"));
    EXPECT(PS "battery/status", "Not charging");
    EXPECT(PS "ac/present", "1");
    EXPECT(PS "ac/online", "0");
    EXPECT(PS "usb/online", "1");
    CHECK(put(PARAM "scenario", "3"));
    EXPECT(PS "battery/present", "0");
    CHECK(missing(PS "battery/capacity", ENODATA));
    CHECK(put(PARAM "scenario", "4"));
    CHECK(missing(PS "battery/voltage_now", ENODATA));
    CHECK(missing(PS "battery/current_now", ENODATA));
    CHECK(put(PARAM "scenario", "5"));
    CHECK(missing(PS "battery/voltage_now", EIO));
    CHECK(put(PARAM "scenario", "0"));
    EXPECT(PS "battery/present", "1");
    EXPECT(PS "battery/voltage_now", "4127200");
    EXPECT(PARAM "writes", "0");
    dprintf(1, "AXP192 read-only power_supply verified\n");
    return 1;
}
#endif

#ifdef CAMERA_CLIENT
#define CIF_OPTIONS "live=1"
#else
#define CIF_OPTIONS ""
#endif

int input_ready(void)
{
    int fd = open("/mid4x10_input_test.ko", O_RDONLY);
    CHECK(fd >= 0 && !syscall(__NR_finit_module, fd, LADDER, 0));
    close(fd);
#ifdef POWER_TEST
    CHECK(power());
#endif
#ifdef CAMERA_GPIO_TEST
    const char *gpio_modules[] = {"/mid4x10_camera_gpio.ko", "/mid4x10_camera_gpio_test.ko"};
    for (unsigned i = 0; i < 2; i++) {
        fd = open(gpio_modules[i], O_RDONLY);
        CHECK(fd >= 0 && !syscall(__NR_finit_module, fd, "", 0));
        close(fd);
    }
#endif
#ifdef CAMERA_TEST
    const char *modules[] = {"/mid4x10_gc0329.ko", "/mid4x10_camera_test.ko"};
    for (unsigned i = 0; i < 2; i++) {
        fd = open(modules[i], O_RDONLY);
        CHECK(fd >= 0 && !syscall(__NR_finit_module, fd, i ? CIF_OPTIONS : "", 0));
        close(fd);
    }
#endif
    CHECK(buttons());
#ifdef POWER_KEY_TEST
    CHECK(power_key());
#endif
    return motion();
}
