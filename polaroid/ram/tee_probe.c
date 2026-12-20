// QEMU only. Discover the normal client device via sysfs, never the supplicant.
#include <fcntl.h>
#include <linux/tee.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

void _start(void)
{
    char buf[32];
    unsigned major_id, minor_id;
    int sys = open("/sys/class/tee/tee0/dev", O_RDONLY);
    ssize_t n = read(sys, buf, sizeof(buf) - 1);
    if (sys < 0 || close(sys) || n <= 0)
        _exit(1);
    buf[n] = 0;
    if (sscanf(buf, "%u:%u", &major_id, &minor_id) != 2 || !major_id || minor_id ||
        mknod("/dev/tee0", S_IFCHR | 0600, makedev(major_id, minor_id)))
        _exit(2);
    int fd = open("/dev/tee0", O_RDWR);
    struct tee_ioctl_version_data info = {0};
    if (fd < 0 || ioctl(fd, TEE_IOC_VERSION, &info))
        _exit(3);
    unsigned required = TEE_GEN_CAP_GP | TEE_GEN_CAP_REG_MEM;
    if (info.impl_id != TEE_IMPL_ID_OPTEE || !(info.impl_caps & TEE_OPTEE_CAP_TZ) ||
        (info.gen_caps & required) != required || (info.gen_caps & TEE_GEN_CAP_PRIVILEGED))
        _exit(4);
    // OP-TEE 4.9 lib/libutee/include/pta_device.h, public device enumeration PTA.
    struct tee_ioctl_open_session_arg open_arg = {
        .uuid = {0x70, 0x11, 0xa6, 0x88, 0xdd, 0xde, 0x40, 0x53,
                 0xa5, 0xa9, 0x7b, 0x3c, 0x4d, 0xdf, 0x13, 0xb8},
        .clnt_login = TEE_IOCTL_LOGIN_PUBLIC,
        .ret = UINT32_MAX,
    };
    struct tee_ioctl_buf_data buf_arg = {
        .buf_ptr = (uintptr_t)&open_arg,
        .buf_len = sizeof(open_arg),
    };
    if (ioctl(fd, TEE_IOC_OPEN_SESSION, &buf_arg) || open_arg.ret)
        _exit(5);
    struct tee_ioctl_close_session_arg end = {.session = open_arg.session};
    if (ioctl(fd, TEE_IOC_CLOSE_SESSION, &end))
        _exit(6);
    static const char ok[] = "Bionic ARM32: OP-TEE client GP TZ REG_MEM and device.pta session verified\n";
    if (write(1, ok, sizeof(ok) - 1) != sizeof(ok) - 1)
        _exit(7);
#ifdef WIRE_TEST
    extern int wire_session(int);
    static const char wire[] = "ARM32 kmr-wire: four shared memory cases verified\n";
    if (!wire_session(fd)) {
        static const char failure[] = "ARM32 kmr-wire exchange failed\n";
        write(1, failure, sizeof(failure) - 1);
        _exit(8);
    }
    if (write(1, wire, sizeof(wire) - 1) != sizeof(wire) - 1)
        _exit(8);
#endif
#ifdef IPC_TEST
#ifdef EARLY_TEST
    extern int hal_early(int);
    static const char ipc[] = "ARM32 kmr-hal earlyBootEnded retained after reconnect\n";
    int result = hal_early(fd);
    if (result == -2) {
        static const char error[] = "ARM32 kmr-hal initial boot state failed\n";
        write(1, error, sizeof(error) - 1);
        _exit(11);
    }
#else
    extern int hal_ipc(int);
    static const char ipc[] = "ARM32 kmr-hal remote Binder calls passed\n";
    int result = hal_ipc(fd);
#endif
    if (result == -1) {
        static const char mismatch[] = "ARM32 kmr-hal remote validation failed\n";
        write(1, mismatch, sizeof(mismatch) - 1);
        _exit(11);
    }
    if (result != 1) {
        static const char error[] = "ARM32 kmr-hal Binder test failed\n";
        write(1, error, sizeof(error) - 1);
        _exit(11);
    }
    _exit(write(1, ipc, sizeof(ipc) - 1) == sizeof(ipc) - 1 ? 0 : 11);
#elif defined(HAL_TEST)
    extern int hal_check(int);
    static const char hal[] = "ARM32 kmr-hal verified across OP-TEE reconnects\n";
    if (hal_check(fd) != 1) {
        static const char error[] = "ARM32 kmr-hal reconnect test failed\n";
        write(1, error, sizeof(error) - 1);
        _exit(10);
    }
    if (write(1, hal, sizeof(hal) - 1) != sizeof(hal) - 1)
        _exit(10);
#endif
    if (close(fd))
        _exit(9);
    _exit(0);
}
