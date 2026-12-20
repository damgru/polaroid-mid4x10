// QEMU-only launchers for two independent init domains.
#include <fcntl.h>
#include <string.h>
#include <unistd.h>

extern int hal_register(int);
extern int hal_lookup(void);

void _start(void)
{
    char context[80] = {};
    int fd = open("/proc/self/attr/current", O_RDONLY);
    if (fd < 0 || read(fd, context, sizeof(context) - 1) <= 0 || close(fd))
        _exit(30);
#ifdef REGISTRY_SERVER
    if (strcmp(context, "u:r:hal_keymint_default:s0"))
        _exit(31);
    fd = open("/dev/tee0", O_RDWR | O_CLOEXEC);
    if (fd < 0)
        _exit(32);
    _exit(hal_register(fd));
#else
    if (strcmp(context, "u:r:keystore:s0"))
        _exit(33);
    alarm(20);
    _exit(hal_lookup());
#endif
}
