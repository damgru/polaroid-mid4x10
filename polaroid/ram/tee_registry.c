// QEMU-only launchers for two independent init domains.
#include <fcntl.h>
#include <string.h>
#include <unistd.h>

extern int hal_register(int);
extern int hal_lookup(void);
extern int hal_discover(void);
extern int hal_agreement(void);
extern int hal_modules(const unsigned char *);
extern int hal_wifi_mac(void);
extern int hal_protector(void);
extern int hal_entropy(const unsigned char *);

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
#ifdef REGISTRY_DISCOVER
    _exit(hal_discover());
#elif defined(EXPECTED_MODULE_HASH)
    static const unsigned char expected[] = { EXPECTED_MODULE_HASH };
    _Static_assert(sizeof(expected) == 32, "SHA-256 module hash size");
    _exit(hal_modules(expected));
#elif defined(REGISTRY_AGREEMENT)
    _exit(hal_agreement());
#elif defined(REGISTRY_WIFI_MAC)
    _exit(hal_wifi_mac());
#elif defined(REGISTRY_PROTECTOR)
    _exit(hal_protector());
#elif defined(REGISTRY_ENTROPY)
    unsigned char data[64];
    if (getentropy(data, sizeof(data)))
        _exit(34);
    int status = hal_entropy(data);
    memset_explicit(data, 0, sizeof(data));
    _exit(status);
#else
    _exit(hal_lookup());
#endif
#endif
}
