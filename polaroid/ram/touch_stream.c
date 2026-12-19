// QEMU only. Read Android's ueventd-created evdev node as shell:input.
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>

struct point { int id, x, y; };

static int find_touch(void)
{
    for (int i = 0; i < 32; ++i) {
        char path[64], name[64] = {0};
        snprintf(path, sizeof(path), "/dev/input/event%d", i);
        int fd = open(path, O_RDONLY | O_NONBLOCK);
        if (fd < 0) continue;
        if (ioctl(fd, EVIOCGNAME(sizeof(name)), name) > 0 && !strcmp(name, "silead_ts"))
            return fd;
        close(fd);
    }
    return -1;
}

void _start(void)
{
    if (getuid() != 2000) _exit(60);
    int fd = find_touch();
    if (fd < 0) _exit(61);
    struct stat st;
    if (fstat(fd, &st) || !S_ISCHR(st.st_mode) || (st.st_mode & 0777) != 0660 ||
        st.st_uid || st.st_gid != 1004) _exit(76);  // AID_INPUT
    struct input_absinfo x, y, slot;
    unsigned long props = 0;
    if (ioctl(fd, EVIOCGABS(ABS_MT_POSITION_X), &x) ||
        ioctl(fd, EVIOCGABS(ABS_MT_POSITION_Y), &y) ||
        ioctl(fd, EVIOCGABS(ABS_MT_SLOT), &slot) ||
        ioctl(fd, EVIOCGPROP(sizeof(props)), &props) < 0 || !(props & (1UL << INPUT_PROP_DIRECT)) ||
        x.minimum || x.maximum != 800 || y.minimum || y.maximum != 480 ||
        slot.minimum || slot.maximum != 9) _exit(62);

    struct point points[10] = {0};
    // Protocol B suppresses unchanged axes even on a new tracking ID.
    // Seed all slots before consuming deltas, as InputReader does on reset.
    int xs[11] = {ABS_MT_POSITION_X}, ys[11] = {ABS_MT_POSITION_Y};
    if (ioctl(fd, EVIOCGMTSLOTS(sizeof(xs)), xs) ||
        ioctl(fd, EVIOCGMTSLOTS(sizeof(ys)), ys)) _exit(75);
    for (int i = 0; i < 10; ++i)
        points[i] = (struct point){-1, xs[i + 1], ys[i + 1]};
    int index = slot.value, button = -1, phase = -1, left = -1, right = -1;
    struct pollfd pollfd = {.fd = fd, .events = POLLIN};
    for (int count = 0; count < 180; ++count) {
        struct input_event ev;
        if (poll(&pollfd, 1, 2000) != 1 || read(fd, &ev, sizeof(ev)) != sizeof(ev)) _exit(63);
        if (ev.type == EV_KEY && ev.code == BTN_TOUCH) button = ev.value;
        if (ev.type == EV_ABS) {
            if (ev.code == ABS_MT_SLOT) index = ev.value;
            if (index < 0 || index >= 10) _exit(64);
            if (ev.code == ABS_MT_TRACKING_ID) points[index].id = ev.value;
            if (ev.code == ABS_MT_POSITION_X) points[index].x = ev.value;
            if (ev.code == ABS_MT_POSITION_Y) points[index].y = ev.value;
        }
        if (ev.type != EV_SYN) continue;
        if (ev.code == SYN_DROPPED) _exit(65);
        if (ev.code != SYN_REPORT) continue;
        // The simulated controller may already be partway through a gesture.
        if (phase < 0) {
            if (button == 0) phase = 0;
            continue;
        }
        struct point *a = NULL, *b = NULL;
        for (int i = 0; i < 10; ++i) {
            if (points[i].id < 0) continue;
            if (b) _exit(66);
            if (!a || points[i].x < a->x) {
                b = a;
                a = &points[i];
            } else {
                b = &points[i];
            }
        }
        if (button != (phase != 4)) _exit(67);
        switch (phase++) {
        case 0:
            if (!a || b || a->x != 400 || a->y != 240) _exit(68);
            break;
        case 1:
            if (!b || a->x != 100 || a->y != 100 || b->x != 700 || b->y != 380) _exit(69);
            left = a->id;
            right = b->id;
            if (left == right) _exit(70);
            break;
        case 2:
            if (!b || a->id != left || b->id != right || a->x || a->y ||
                b->x != 800 || b->y != 480) _exit(71);
            break;
        case 3:
            if (!a || b || a->id != right || a->x != 780 || a->y != 466) _exit(72);
            break;
        case 4:
            _exit(a ? 73 : 0);
        }
    }
    _exit(74);
}
