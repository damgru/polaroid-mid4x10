// Diskless QEMU only. Run the exact probe as PID 1 and read from the
// host side of dummy_hcd in a separate process. Never send tty input.
#include "arm_io.h"

static int receive_pair(void)
{
    static const long long interval[] = {0, 100000000};
    long fd = -1;
    for (int i = 0; i < 80 && fd < 0; i++) {
        syscall5(407, 1, 0, (word)interval, 0, 0);
        fd = syscall5(5, (word)"/dev/ttyACM0", 0400 | 04000, 0, 0, 0);
    }
    if (fd < 0)
        return 0;

    // ARM TCGETS and TCSETS. Keep canonical lines but disable local echo.
    unsigned int settings[16];
    if (syscall5(54, fd, 0x5401, (word)settings, 0, 0) < 0)
        return 0;
    settings[3] &= ~(8U | 64U); // ECHO, ECHONL
    if (syscall5(54, fd, 0x5402, (word)settings, 0, 0) < 0)
        return 0;
    say("ACM receiver ready\n");
    int reports = 0;
    for (int i = 0; i < 100; i++) {
        char line[256];
        long count = syscall5(3, fd, (word)line, sizeof(line) - 1, 0, 0);
        if (count > 0) {
            line[count] = 0;
            say("ACM RX ");
            say(line);
            if (line[0] == 'M' && ++reports == 2) {
                syscall5(6, fd, 0, 0, 0, 0);
                return 1;
            }
        } else {
            syscall5(407, 1, 0, (word)interval, 0, 0);
        }
    }
    return 0;
}

static int link_state(int connected)
{
#ifdef ACM_SOFT_CONNECT
    const char *path = "/sys/class/udc/dummy_udc.0/soft_connect";
    const char *command = connected ? "connect" : "disconnect";
    long size = connected ? 7 : 10;
#else
    const char *path = "/sys/devices/platform/dummy_hcd.0/usb1/1-1/authorized";
    const char *command = connected ? "1" : "0";
    long size = 1;
#endif
    long fd = syscall5(5, (word)path, 1, 0, 0, 0);
    if (fd < 0)
        return 0;
    long sent = syscall5(4, fd, (word)command, size, 0, 0);
    syscall5(6, fd, 0, 0, 0, 0);
    return sent == size;
}

static void receiver(void)
{
    static const long long pause[] = {2, 0};
    if (!receive_pair() ||
        syscall5(21, (word)"sysfs", (word)"/sys", (word)"sysfs", 14, 0) < 0 ||
        !link_state(0))
        return;
    say("ACM disconnected\n");
    if (syscall5(407, 1, 0, (word)pause, 0, 0) < 0 || !link_state(1))
        return;
    say("ACM reconnect requested\n");
    receive_pair();
}

void _start(void)
{
    if (syscall5(20, 0, 0, 0, 0, 0) == 1) {
#ifdef ACM_PMIC_BUS
        // Only the test wrapper loads the virtual adapter. PID 1 loads its own client.
        long fd = syscall5(5, (word)"/mid4x10_bus_test.ko", 0, 0, 0, 0);
        if (fd < 0 || syscall5(379, fd, (word)"", 0, 0, 0))
            syscall5(1, 1, 0, 0, 0, 0);
        syscall5(6, fd, 0, 0, 0, 0);
#endif
        long pid = syscall5(2, 0, 0, 0, 0, 0);
        if (pid > 0) {
            const char *args[] = {"/init", 0};
            const char *env[] = {0};
            syscall5(11, (word)args[0], (word)args, (word)env, 0, 0);
        } else if (pid == 0) {
            receiver();
        }
    }
    syscall5(1, 1, 0, 0, 0, 0);
}
