// QEMU-only Bionic client for the first evdev device on the test kernel.
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <linux/input.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#ifdef TOUCH_RAW
enum { MAX_X = 1664, MAX_Y = 896, PRESS_X = 1264, PRESS_Y = 656 };
#else
enum { MAX_X = 800, MAX_Y = 480, PRESS_X = 400, PRESS_Y = 240 };
#endif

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
        if (ev.type == EV_SYN && ev.code == SYN_REPORT) {
            if (down && (x != PRESS_X || y != PRESS_Y)) {
                dprintf(1, "Silead press (%d,%d), expected (%d,%d)\n", x, y, PRESS_X, PRESS_Y);
                return 0;
            }
            return tracking && button == down;
        }
    }
    return 0;
}

#ifdef TOUCH_CYCLE
static int pair_frame(int fd, const char *action, int down, int ids[2])
{
    int trigger = open("/sys/module/mid4x10_touch_test/parameters/contact", O_WRONLY);
    if (trigger < 0)
        return 0;
    ssize_t size = strlen(action);
    ssize_t sent = write(trigger, action, size);
    close(trigger);
    if (sent != size)
        return 0;

    int count = 0, button = -1;
    struct input_event ev;
    while (read(fd, &ev, sizeof(ev)) == sizeof(ev)) {
        if (ev.type == EV_KEY && ev.code == BTN_TOUCH)
            button = ev.value;
        if (ev.type == EV_ABS && ev.code == ABS_MT_TRACKING_ID) {
            if (count >= 2 || (down ? ev.value < 0 : ev.value != -1))
                return 0;
            if (down)
                ids[count] = ev.value;
            ++count;
        }
        if (ev.type == EV_SYN) {
            if (ev.code != SYN_REPORT || count != 2 || button != down)
                return 0;
            int slots[11] = {ABS_MT_TRACKING_ID};
            if (ioctl(fd, EVIOCGMTSLOTS(sizeof(slots)), slots) < 0)
                return 0;
#ifdef TOUCH_RAW
            int x[11] = {ABS_MT_POSITION_X}, y[11] = {ABS_MT_POSITION_Y};
            if (ioctl(fd, EVIOCGMTSLOTS(sizeof(x)), x) < 0 ||
                ioctl(fd, EVIOCGMTSLOTS(sizeof(y)), y) < 0)
                return 0;
            int positions = 0;
#endif
            int seen = 0;
            for (int i = 1; i <= 10; ++i) {
                if (slots[i] < 0)
                    continue;
                if (!down || (slots[i] != ids[0] && slots[i] != ids[1]))
                    return 0;
                int bit = slots[i] == ids[0] ? 1 : 2;
                if (seen & bit)
                    return 0;
                seen |= bit;
#ifdef TOUCH_RAW
                if (x[i] == 832 && y[i] == 448)
                    positions |= 1;
                if (x[i] == 1152 && y[i] == 640)
                    positions |= 2;
#endif
            }
#ifdef TOUCH_RAW
            if (down && positions != 3)
                return 0;
#endif
            return seen == (down ? 3 : 0) &&
                   read(fd, &ev, sizeof(ev)) == -1 && errno == EAGAIN;
        }
    }
    return 0;
}

static int cycle(int fd)
{
    int old[2], fresh[2];
    if (!pair_frame(fd, "pair", 1, old))
        return 0;
    if (!pair_frame(fd, "cycle", 0, old)) {
        int slots[11] = {ABS_MT_TRACKING_ID};
        if (ioctl(fd, EVIOCGMTSLOTS(sizeof(slots)), slots) == 0) {
            int active = 0;
            for (int i = 1; i <= 10; ++i)
                active += slots[i] >= 0;
            dprintf(1, "Missing suspend release frame, %d active slots\n", active);
        }
        return 0;
    }
    if (!pair_frame(fd, "pair", 1, fresh) || !pair_frame(fd, "0", 0, fresh))
        return 0;
    for (int i = 0; i < 2; ++i)
        if (fresh[i] == old[0] || fresh[i] == old[1])
            return 0;
    return 1;
}
#endif

#ifdef TOUCH_FIVE
static int check_edges(int fd, const char *action)
{
    int trigger = open("/sys/module/mid4x10_touch_test/parameters/contact", O_WRONLY);
    if (trigger < 0)
        return 0;
    ssize_t size = strlen(action);
    ssize_t sent = write(trigger, action, size);
    close(trigger);
    if (sent != size)
        return 0;

    struct input_event ev;
    int count = 0, down = 0;
    while (read(fd, &ev, sizeof(ev)) == sizeof(ev)) {
        if (ev.type == EV_KEY && ev.code == BTN_TOUCH)
            down = ev.value;
        if (ev.type == EV_ABS && ev.code == ABS_MT_TRACKING_ID && ev.value >= 0)
            ++count;
        if (ev.type != EV_SYN)
            continue;
        int ids[11] = {ABS_MT_TRACKING_ID};
        int x[11] = {ABS_MT_POSITION_X}, y[11] = {ABS_MT_POSITION_Y};
        if (ev.code != SYN_REPORT || !down || count != 5 ||
            ioctl(fd, EVIOCGMTSLOTS(sizeof(ids)), ids) < 0 ||
            ioctl(fd, EVIOCGMTSLOTS(sizeof(x)), x) < 0 ||
            ioctl(fd, EVIOCGMTSLOTS(sizeof(y)), y) < 0)
            return 0;
        unsigned int seen = 0;
        for (int i = 1; i <= 10; ++i) {
            if (ids[i] < 0)
                continue;
            if (x[i] == MAX_X / 2 && y[i] == MAX_Y / 2)
                seen |= 16;
            else if ((x[i] == 0 || x[i] == MAX_X) && (y[i] == 0 || y[i] == MAX_Y))
                seen |= 1U << ((x[i] != 0) + 2 * (y[i] != 0));
            else {
                dprintf(1, "Silead unexpected edge (%d,%d)\n", x[i], y[i]);
                return 0;
            }
        }
        return seen == 31 && frame(fd, 0);
    }
    return 0;
}
#endif

int touch_ready(void)
{
    static const char ok[] = "MIDB147PCE51: Silead simulated press and release via evdev\n";
    if (mknod("/dev/touch-test", S_IFCHR | 0600, makedev(13, 64)))
        return 0;
    int fd = open("/dev/touch-test", O_RDONLY | O_NONBLOCK);
    struct input_absinfo x, y;
    if (fd < 0 || ioctl(fd, EVIOCGABS(ABS_MT_POSITION_X), &x) ||
        ioctl(fd, EVIOCGABS(ABS_MT_POSITION_Y), &y) ||
        x.minimum != 0 || x.maximum != MAX_X || y.minimum != 0 || y.maximum != MAX_Y ||
        !frame(fd, 1) || !frame(fd, 0))
        return 0;
#ifdef TOUCH_CYCLE
    static const char pass[] = "Silead pair released on suspend and fresh IDs after resume\n";
    for (int i = 0; i < 3; ++i)
        if (!cycle(fd))
            return 0;
    if (write(1, pass, sizeof(pass) - 1) != sizeof(pass) - 1)
        return 0;
#endif
#ifdef TOUCH_FIVE
    if (!check_edges(fd, "edges") || !check_edges(fd, "excess"))
        return 0;
    dprintf(1, "Silead five positions in 24 bytes verified\n");
#endif
#ifdef TOUCH_RAW
    dprintf(1, "Silead inverted raw axes verified\n");
#endif
    close(fd);
    return write(1, ok, sizeof(ok) - 1) == sizeof(ok) - 1;
}
