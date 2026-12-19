// QEMU-only Bionic client for the first evdev device on the test kernel.
#include <fcntl.h>
#include <linux/input.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

static int frame(int fd, int down)
{
    int trigger = open("/sys/module/mid4x10_touch_test/parameters/contact", O_WRONLY);
    if (trigger < 0 || write(trigger, down ? "1" : "0", 1) != 1)
        return 0;
    close(trigger);
    int tracking = 0, x = -1, y = -1, button = -1;
    struct input_event ev;
    while (read(fd, &ev, sizeof(ev)) == sizeof(ev)) {
        if (ev.type == EV_KEY && ev.code == BTN_TOUCH)
            button = ev.value;
        if (ev.type == EV_ABS) {
            if (ev.code == ABS_MT_TRACKING_ID)
                tracking = down ? ev.value >= 0 : ev.value == -1;
            if (ev.code == ABS_MT_POSITION_X)
                x = ev.value;
            if (ev.code == ABS_MT_POSITION_Y)
                y = ev.value;
        }
        if (ev.type == EV_SYN && ev.code == SYN_REPORT)
            return tracking && button == down && (!down || (x == 400 && y == 240));
    }
    return 0;
}

int touch_ready(void)
{
    static const char ok[] = "MIDB147PCE51: Silead simulated press and release via evdev\n";
    if (mknod("/dev/touch-test", S_IFCHR | 0600, makedev(13, 64)))
        return 0;
    int fd = open("/dev/touch-test", O_RDONLY | O_NONBLOCK);
    struct input_absinfo x, y;
    if (fd < 0 || ioctl(fd, EVIOCGABS(ABS_MT_POSITION_X), &x) ||
        ioctl(fd, EVIOCGABS(ABS_MT_POSITION_Y), &y) ||
        x.minimum != 0 || x.maximum != 800 || y.minimum != 0 || y.maximum != 480 ||
        !frame(fd, 1) || !frame(fd, 0))
        return 0;
    close(fd);
    return write(1, ok, sizeof(ok) - 1) == sizeof(ok) - 1;
}
