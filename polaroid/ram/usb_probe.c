// QEMU only. Both USB endpoints live inside the ARM guest.
#include <errno.h>
#include <fcntl.h>
#include <linux/aio_abi.h>
#include <linux/usb/functionfs.h>
#include <linux/usbdevice_fs.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <time.h>
#include <unistd.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "USB failure line %d errno %d: %s\n", __LINE__, errno, #test); return 0; \
} } while (0)
#define G "/config/usb_gadget/g1"
#define B G "/configs/b.1"
#define F G "/functions/ffs."
#define DEV "/dev/usb-ffs/"

extern int descriptors(int fd, int function);
static const char *names[] = {"adb", "mtp", "ptp"};
static int controls[3];
static aio_context_t ctx;

static int put(const char *path, const char *value)
{
    int fd = open(path, O_WRONLY);
    CHECK(fd >= 0);
    CHECK(write(fd, value, strlen(value)) == (ssize_t)strlen(value));
    return !close(fd);
}

static int prepare(unsigned fn)
{
    char path[80];
    snprintf(path, sizeof(path), F "%s", names[fn]);
    CHECK(!mkdir(path, 0700));
    snprintf(path, sizeof(path), DEV "%s", names[fn]);
    CHECK(!mkdir(path, 0700));
    CHECK(!mount(names[fn], path, "functionfs", MS_NODEV | MS_NOSUID | MS_NOEXEC,
                 fn ? "rmode=0770,fmode=0660,uid=1024,gid=1024,no_disconnect=1" :
                      "rmode=0770,fmode=0660,uid=2000,gid=2000"));
    snprintf(path, sizeof(path), DEV "%s/ep0", names[fn]);
    controls[fn] = open(path, O_RDWR);
    CHECK(controls[fn] >= 0 && descriptors(controls[fn], fn));
    return 1;
}

// Queue the device request before issuing a blocking host transfer. A short
// packet ends each transfer without relying on zero-length packet behavior.
static int transfer(int host, unsigned fn, unsigned ep, unsigned address)
{
    char path[80];
    unsigned char src[8192], dst[8192];
    int in = address & USB_DIR_IN;
    unsigned length = 8081;
    for (unsigned i = 0; i < length; ++i)
        src[i] = (unsigned char)(i * 13 + fn * 5 + ep);
    memset(dst, 0, sizeof(dst));
    snprintf(path, sizeof(path), DEV "%s/ep%u", names[fn], ep);
    int fd = open(path, O_RDWR);
    CHECK(fd >= 0);
    struct iocb request = {
        .aio_lio_opcode = in ? IOCB_CMD_PWRITE : IOCB_CMD_PREAD,
        .aio_fildes = fd, .aio_buf = (uintptr_t)(in ? src : dst),
        .aio_nbytes = in ? length : sizeof(dst),
    };
    struct iocb *queue[] = {&request};
    CHECK(syscall(__NR_io_submit, ctx, 1, queue) == 1);
    struct usbdevfs_bulktransfer bulk = {
        .ep = address, .len = in ? sizeof(dst) : length,
        .timeout = 2000, .data = in ? dst : src,
    };
    CHECK(ioctl(host, USBDEVFS_BULK, &bulk) == (int)length);
    struct timespec timeout = {.tv_sec = 2};
    struct io_event event;
    CHECK(syscall(__NR_io_getevents, ctx, 1, 1, &event, &timeout) == 1);
    CHECK(event.res == length && !event.res2 && !memcmp(src, dst, length));
    return !close(fd);
}

extern const char *gadget_state(const char *state);
static int monitor, state_fd;

static int await_state(const char *expected)
{
    // Match NativeGadgetMonitorThread. Notifications may coalesce during reset.
    for (int i = 0; i < 10; ++i) {
        struct epoll_event event;
        CHECK(epoll_wait(monitor, &event, 1, 2000) == 1 && (event.events & EPOLLPRI));
        char state[20] = {0};
        CHECK(lseek(state_fd, 0, SEEK_SET) == 0);
        CHECK(read(state_fd, state, sizeof(state) - 1) > 0);
        const char *name = gadget_state(state);
        if (name && !strcmp(name, expected)) {
            dprintf(1, "UDC %s\n", name);
            return 1;
        }
    }
    return 0;
}

static int exercise(unsigned fn, unsigned adb, const char *pid, unsigned device)
{
    char node[64];
    CHECK(put(G "/idProduct", pid));
    CHECK(!symlink(fn == 1 ? F "mtp" : fn == 2 ? F "ptp" : F "adb", B "/f1"));
    if (adb)
        CHECK(!symlink(F "adb", B "/f2"));
    CHECK(put(G "/UDC", "dummy_udc.0"));
    snprintf(node, sizeof(node), "/dev/host-%03u", device);
    CHECK(!mknod(node, S_IFCHR | 0600, makedev(189, device - 1)));
    int host = -1;
    for (int i = 0; i < 300 && host < 0; i++) {
        usleep(10000);
        host = open(node, O_RDWR);
    }
    CHECK(host >= 0 && ioctl(host, USBDEVFS_GET_SPEED, 0) == USB_SPEED_HIGH);
    CHECK(await_state("CONFIGURED"));
    unsigned char config[256];
    struct usbdevfs_ctrltransfer get = {
        .bRequestType = USB_DIR_IN, .bRequest = USB_REQ_GET_DESCRIPTOR,
        .wValue = USB_DT_DEVICE << 8, .wLength = sizeof(config),
        .timeout = 2000, .data = config,
    };
    CHECK(ioctl(host, USBDEVFS_CONTROL, &get) == USB_DT_DEVICE_SIZE);
    CHECK(config[8] == 0x07 && config[9] == 0x22);
    CHECK((unsigned)(config[10] | config[11] << 8) == strtoul(pid, NULL, 0));
    get.wValue = USB_DT_CONFIG << 8;
    int total = ioctl(host, USBDEVFS_CONTROL, &get);
    CHECK(total >= 9 && config[4] == 1 + adb);
    unsigned index = 0, function = fn, bulk = 0, directions = 0;
    for (int pos = 0; pos < total; pos += config[pos]) {
        unsigned char *p = config + pos;
        CHECK(total - pos >= 2 && p[0] >= 2 && p[0] <= total - pos);
        if (p[1] == USB_DT_INTERFACE) {
            CHECK(p[0] >= 9 && p[2] == index && index < 1 + adb);
            if (index) {
                CHECK(bulk == 2 && directions == 3);
                function = bulk = directions = 0;
            }
            CHECK(p[4] == (function ? 3 : 2));
            CHECK(p[5] == (function ? USB_CLASS_STILL_IMAGE : 0xff));
            CHECK(p[6] == (function ? 1 : 0x42) && p[7] == 1);
            CHECK(ioctl(host, USBDEVFS_CLAIMINTERFACE, &index) == 0);
            index++;
        } else if (p[1] == USB_DT_ENDPOINT) {
            CHECK(p[0] >= 7);
            if (p[3] != USB_ENDPOINT_XFER_BULK)
                continue;
            CHECK(p[4] == 0 && p[5] == 2);
            directions |= (p[2] & USB_DIR_IN) ? 1 : 2;
            CHECK(transfer(host, function, ++bulk, p[2]));
        }
    }
    CHECK(index == 1 + adb && bulk == 2 && directions == 3);
    CHECK(!close(host));
    CHECK(put(G "/UDC", "\n"));
#ifdef USB_DISCONNECT
    CHECK(await_state("DISCONNECTED"));
#endif
    CHECK(!unlink(B "/f1"));
    if (adb)
        CHECK(!unlink(B "/f2"));
    dprintf(1, "USB %s%s 480 Mbps enumeration and AIO verified\n",
            names[fn], adb ? ",adb" : "");
    return 1;
}

int usb_ready(void)
{
    int fd = open("/dummy_hcd.ko", O_RDONLY);
    CHECK(fd >= 0 && !syscall(__NR_finit_module, fd, "", 0));
    close(fd);
    state_fd = open("/sys/class/udc/dummy_udc.0/state", O_RDONLY);
    monitor = epoll_create1(EPOLL_CLOEXEC);
    struct epoll_event ev = {.events = EPOLLPRI, .data.fd = state_fd};
    CHECK(state_fd >= 0 && monitor >= 0 && !epoll_ctl(monitor, EPOLL_CTL_ADD, state_fd, &ev));
    CHECK(await_state("DISCONNECTED"));
    CHECK(!mkdir("/config", 0700));
    CHECK(!mount("none", "/config", "configfs", MS_NODEV | MS_NOSUID | MS_NOEXEC, NULL));
    CHECK(!mkdir(G, 0700) && !mkdir(B, 0700) && !mkdir(DEV, 0755));
    CHECK(put(G "/idVendor", "0x2207"));
    CHECK(prepare(0) && prepare(1) && prepare(2));
    CHECK(!syscall(__NR_io_setup, 8, &ctx));
    CHECK(exercise(0, 0, "0x0006", 2));
    CHECK(exercise(1, 0, "0x0001", 3));
    CHECK(exercise(1, 1, "0x0011", 4));
    CHECK(exercise(2, 0, "0x0002", 5));
    CHECK(exercise(2, 1, "0x0012", 6));
    CHECK(!close(monitor) && !close(state_fd));
    CHECK(!syscall(__NR_io_destroy, ctx));
    for (int i = 0; i < 3; i++)
        close(controls[i]);
    dprintf(1, "FunctionFS ADB MTP PTP high-speed AIO round trips passed\n");
    return 1;
}
