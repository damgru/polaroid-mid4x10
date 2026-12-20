// Optional first process for the SD probe only. No block device access.
typedef unsigned long word;
enum { LIMIT = 4096 };

static int equal(const char *p, word n, const char *s)
{
    while (n && *s && *p == *s) {
        ++p;
        ++s;
        --n;
    }
    return !n && !*s;
}

static int valid_uuid(void)
{
    const char *uuid = SD_BOOT_UUID;
    int nonzero = 0;
    if (sizeof(SD_BOOT_UUID) != 37)
        return 0;
    for (word i = 0; i < 36; ++i) {
        char c = uuid[i];
        if (i == 8 || i == 13 || i == 18 || i == 23) {
            if (c != '-')
                return 0;
        } else {
            if (!(c >= '0' && c <= '9') && !(c >= 'a' && c <= 'f'))
                return 0;
            nonzero |= c != '0';
        }
    }
    return nonzero;
}

// Linux 7.3.9 fs/proc/bootconfig.c emits quoted values and a final LF.
// Accept only the two fields packed by sd_bootconfig(), in either order.
#define HARDWARE "androidboot.hardware = \"mid4x10\"\n"
#define BOOT_UUID "androidboot.boot_part_uuid = \"" SD_BOOT_UUID "\"\n"

int sd_guard_accept(const char *cmdline, word cmd_len, const char *bootconfig, word xbc_len)
{
    if (!cmdline || !bootconfig || !cmd_len || cmd_len > LIMIT || xbc_len > LIMIT ||
        cmdline[cmd_len - 1] != '\n' || !valid_uuid() ||
        !(equal(bootconfig, xbc_len, HARDWARE BOOT_UUID) ||
          equal(bootconfig, xbc_len, BOOT_UUID HARDWARE)))
        return 0;

    int medium = 0, hardware = 0, uuid = 0;
    word pos = 0;
    --cmd_len;
    while (pos < cmd_len) {
        if (cmdline[pos] == ' ') {
            ++pos;
            continue;
        }
        word start = pos;
        while (pos < cmd_len && cmdline[pos] != ' ') {
            char c = cmdline[pos++];
            // This loader emits plain tokens. Reject ambiguous quoting and controls.
            if (c < '!' || c > '~' || c == '"' || c == '\'' || c == '\\')
                return 0;
        }
        const char *arg = cmdline + start;
        word len = pos - start, key = 0;
        while (key < len && arg[key] != '=')
            ++key;
        if (equal(arg, key, "--"))
            return 0;
        if (equal(arg, key, "storagemedia")) {
            if (medium++ || !equal(arg, len, "storagemedia=sd"))
                return 0;
        } else if (equal(arg, key, "androidboot.boot_part_uuid")) {
            if (uuid++ || !equal(arg, len, "androidboot.boot_part_uuid=" SD_BOOT_UUID))
                return 0;
        } else if (equal(arg, key, "androidboot.hardware")) {
            if (hardware++ || !equal(arg, len, "androidboot.hardware=mid4x10"))
                return 0;
        } else if (equal(arg, key, "androidboot.storagemedia") ||
                   equal(arg, key, "androidboot.bootdevice") ||
                   equal(arg, key, "androidboot.boot_device") ||
                   equal(arg, key, "androidboot.boot_devices")) {
            return 0;
        }
    }
    return medium == 1;
}

#ifndef SD_GUARD_HOST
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

static word read_proc(const char *path, char *buf)
{
    long fd = syscall5(5, (word)path, 0, 0, 0, 0);
    if (fd < 0)
        return 0;
    word used = 0;
    while (used <= LIMIT) {
        long n = syscall5(3, fd, (word)(buf + used), LIMIT + 1 - used, 0, 0);
        if (n < 0) {
            used = 0;
            break;
        }
        if (!n)
            break;
        used += n;
    }
    return syscall5(6, fd, 0, 0, 0, 0) == 0 && used <= LIMIT ? used : 0;
}

static void say(const char *s, word n)
{
    while (n) {
        long written = syscall5(4, 1, (word)s, n, 0, 0);
        if (written <= 0)
            return;
        s += written;
        n -= written;
    }
}

__attribute__((used, noreturn)) static void guard_main(word *stack)
{
    static char cmdline[LIMIT + 1], bootconfig[LIMIT + 1];
    static const char accepted[] = "MID4X10: SD guard accepted\n";
    static const char rejected[] = "MID4X10: SD guard rejected\n";
    if (syscall5(20, 0, 0, 0, 0, 0) != 1)
        syscall5(1, 1, 0, 0, 0, 0);

    // MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC. No mounts survive exec.
    if (*stack && syscall5(21, (word)"proc", (word)"/proc", (word)"proc", 15, 0) == 0) {
        word cmd_len = read_proc("/proc/cmdline", cmdline);
        word xbc_len = read_proc("/proc/bootconfig", bootconfig);
        int valid = sd_guard_accept(cmdline, cmd_len, bootconfig, xbc_len);
        if (syscall5(52, (word)"/proc", 0, 0, 0, 0) == 0 && valid) {
            word *argv = stack + 1;
            word *envp = argv + *stack + 1;
            argv[0] = (word)"/init";
            say(accepted, sizeof(accepted) - 1);
            syscall5(11, (word)"/init.android", (word)argv, (word)envp, 0, 0);
        }
    }
    say(rejected, sizeof(rejected) - 1);
    for (;;)
        syscall5(29, 0, 0, 0, 0, 0); // pause, never exit PID 1 or request reboot
}

// Pass the original argc, argv and envp on the ELF entry stack to C.
__attribute__((naked, noreturn)) void _start(void)
{
    __asm__ volatile("mov r0, sp\n"
                     "b guard_main");
}
#endif
