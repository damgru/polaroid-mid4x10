// QEMU-only NDK client. No in-process context manager or host Binder device.
// The API 37 platform header uses the C++ struct name without a C typedef.
typedef struct AServiceManager_NotificationRegistration AServiceManager_NotificationRegistration;
#include <android/binder_manager.h>
#include <android/binder_ibinder.h>
#include <fcntl.h>
#include <string.h>
#include <unistd.h>

void _start(void)
{
    char context[80] = {};
    int fd = open("/proc/self/attr/current", O_RDONLY);
    if (getuid() != 2000 || fd < 0 || read(fd, context, sizeof(context) - 1) <= 0 ||
        strcmp(context, "u:r:dumpstate:s0"))
        _exit(30);
    close(fd);
    for (unsigned i = 0; i < 3; i++) {
        AIBinder *manager = AServiceManager_checkService("manager");
        if (!manager || !AIBinder_isRemote(manager))
            _exit(31);
        if (AIBinder_ping(manager) != STATUS_OK)
            _exit(32);
        AIBinder_decStrong(manager);
    }
    _exit(0);
}
