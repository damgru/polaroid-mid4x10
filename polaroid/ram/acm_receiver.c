// Diskless QEMU only. Run the exact probe as PID 1 and read from the
// host side of dummy_hcd in a separate process. Never send tty input.
#include "arm_io.h"

static void receiver(void)
{
    static const long long interval[] = {0, 100000000};
    long fd = -1;
    for (int i = 0; i < 80 && fd < 0; i++) {
        syscall5(407, 1, 0, (word)interval, 0, 0);
        fd = syscall5(5, (word)"/dev/ttyACM0", 0400 | 04000, 0, 0, 0);
    }
    if (fd < 0)
        return;

    // ARM TCGETS and TCSETS. Keep canonical lines but disable local echo.
    unsigned int settings[16];
    if (syscall5(54, fd, 0x5401, (word)settings, 0, 0) < 0)
        return;
    settings[3] &= ~(8U | 64U); // ECHO, ECHONL
    if (syscall5(54, fd, 0x5402, (word)settings, 0, 0) < 0)
        return;
    say("ACM receiver ready\n");
    for (int i = 0; i < 100; i++) {
        char line[256];
        long count = syscall5(3, fd, (word)line, sizeof(line) - 1, 0, 0);
        if (count > 0) {
            line[count] = 0;
            say("ACM RX ");
            say(line);
        } else {
            syscall5(407, 1, 0, (word)interval, 0, 0);
        }
    }
}

void _start(void)
{
    if (syscall5(20, 0, 0, 0, 0, 0) == 1) {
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
