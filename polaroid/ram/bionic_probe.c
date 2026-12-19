// QEMU-only child. Resolve all these functions through the Android linker.
extern int getpid(void);
extern int getppid(void);
extern unsigned long getauxval(unsigned long);
extern int write(int, const void *, unsigned);
extern void _exit(int) __attribute__((noreturn));

void _start(void)
{
    static const char ok[] = "MIDB147PCE51: Bionic ARM child ready\n";
    // AT_HWCAP bit 12 is NEON on ARM. AT_PAGESZ is 6.
    if (getpid() <= 1 || getppid() != 1 || !(getauxval(16) & (1UL << 12)) ||
        getauxval(6) != 4096)
        _exit(1);
    _exit(write(1, ok, sizeof(ok) - 1) == sizeof(ok) - 1 ? 0 : 2);
}
