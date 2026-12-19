// Freestanding ARM EABI PID 1. No block devices, shell or network access.
typedef unsigned long word;

static long syscall5(word nr, word a, word b, word c, word d, word e)
{
    register word r0 __asm__("r0") = a;
    register word r1 __asm__("r1") = b;
    register word r2 __asm__("r2") = c;
    register word r3 __asm__("r3") = d;
    register word r4 __asm__("r4") = e;
    register word r7 __asm__("r7") = nr;
    __asm__ volatile("svc 0" : "+r"(r0)
                     : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r7)
                     : "memory", "cc");
    return (long)r0;
}

static void say(const char *text)
{
    word size = 0;
    while (text[size])
        size++;
    while (size) {
        long written = syscall5(4, 1, (word)text, size, 0, 0);
        if (written <= 0)
            break;
        text += written;
        size -= written;
    }
}

static int first_line(const char *file)
{
    char line[128];
    long fd = syscall5(5, (word)file, 0, 0, 0, 0);
    if (fd < 0)
        return 0;
    long n = syscall5(3, fd, (word)line, sizeof(line) - 1, 0, 0);
    syscall5(6, fd, 0, 0, 0, 0);
    if (n <= 0)
        return 0;
    line[n] = 0;
    for (long i = 0; i < n; i++)
        if (line[i] == '\n')
            line[i] = 0;
    say(line);
    say("\n");
    return 1;
}

// Android 17 rootdir/init.rc mounts binderfs with stats=global and
// expects these three device nodes. BINDER_VERSION is _IOWR('b', 9, int).
static int protocol8(const char *node)
{
    long fd = syscall5(5, (word)node, 2, 0, 0, 0);
    if (fd < 0)
        return 0;
    int version = 0;
    long ret = syscall5(54, fd, 0xc0046209, (word)&version, 0, 0);
    syscall5(6, fd, 0, 0, 0, 0);
    return ret == 0 && version == 8;
}

static int binder_ready(void)
{
    const char *path = "/dev/binderfs";
    return syscall5(39, (word)path, 0755, 0, 0, 0) == 0 &&
           syscall5(21, (word)"binder", (word)path, (word)"binder",
                    0, (word)"stats=global") == 0 &&
           protocol8("/dev/binderfs/binder") &&
           protocol8("/dev/binderfs/hwbinder") &&
           protocol8("/dev/binderfs/vndbinder");
}

void _start(void)
{
    // Linux opens /dev/console for the initial process.
    say("MIDB147PCE51: ARM init entered\n");
    if (syscall5(20, 0, 0, 0, 0, 0) == 1 &&
        syscall5(21, (word)"proc", (word)"/proc", (word)"proc", 14, 0) == 0 &&
        first_line("/proc/sys/kernel/osrelease") && first_line("/proc/meminfo"))
        say("MIDB147PCE51: PID1 ready\n");
    else
        say("MIDB147PCE51: probe failed\n");
    if (binder_ready())
        say("MIDB147PCE51: binderfs protocol 8 x3 ready\n");
    else
        say("MIDB147PCE51: binderfs unavailable or incompatible\n");
    for (;;)
        syscall5(29, 0, 0, 0, 0, 0); // pause
}
