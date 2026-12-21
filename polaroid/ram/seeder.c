// Diskless ARM guest only. Simulate init's listening socket and service identity.
// Neither the provider nor client data leaves the guest.
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#define CHECK(x)                                                                                   \
    do {                                                                                           \
        if (!(x)) {                                                                                \
            dprintf(1, "seeder test failed line %d errno %d\n", __LINE__, errno);                  \
            _exit(1);                                                                              \
        }                                                                                          \
    } while (0)
#define SEEDER "/system/bin/prng_seeder"
#define AID 1092
enum scenario { STOCK, ABSENT, LATE, READY };

static long long now_ms(void) {
    struct timespec ts;
    CHECK(!clock_gettime(CLOCK_MONOTONIC, &ts));
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void load_module(const char *path) {
    int fd = open(path, O_RDONLY);
    CHECK(fd >= 0 && !syscall(__NR_finit_module, fd, "", 0));
    close(fd);
}

static void trial(enum scenario mode) {
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = "/dev/socket/prng_seeder"};
    int listener = socket(AF_UNIX, SOCK_STREAM, 0);
    CHECK(listener >= 0 && !bind(listener, (void *)&addr, sizeof(addr)) && !listen(listener, 4));
    CHECK(!chown(addr.sun_path, AID, AID) && !chmod(addr.sun_path, 0666));
    long long start = now_ms();
    pid_t pid = fork();
    CHECK(pid >= 0);
    if (!pid) {
        char env[64];
        snprintf(env, sizeof(env), "ANDROID_SOCKET_prng_seeder=%d", listener);
        CHECK(!setgroups(0, NULL) && !setgid(AID) && !setuid(AID));
        char *argv[] = {SEEDER,   mode == STOCK ? NULL : "--timeout-ms",
                        WAIT_MS,  "--retry-interval-ms",
                        RETRY_MS, NULL};
        char *envp[] = {env, NULL};
        execve(SEEDER, argv, envp);
        dprintf(1, "exec failed errno %d\n", errno);
        _exit(2);
    }
    close(listener);
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    CHECK(fd >= 0 && !connect(fd, (void *)&addr, sizeof(addr)));
    struct pollfd p = {fd, POLLIN, 0};
    if (mode == STOCK || mode == ABSENT) {
        CHECK(poll(&p, 1, 8500) == 1 && (p.revents & POLLHUP));
        long long elapsed = now_ms() - start;
        CHECK(mode == STOCK ? elapsed < 5000 : elapsed >= 5000);
        char sentinel;
        int n = recv(fd, &sentinel, 1, MSG_DONTWAIT);
        CHECK(n == 0 || (n == -1 && errno == ECONNRESET));
        // setup drops the socket before printing its error and parking.
        usleep(300000);
    } else {
        if (mode == LATE) {
            CHECK(poll(&p, 1, 1200) == 0);
#ifdef RK_RNG_GUEST
            load_module("/rk_rng_guest.ko");
#else
            load_module("/virtio-rng.ko");
#endif
        }
        CHECK(poll(&p, 1, 5000) == 1);
        unsigned char buf[496];
        CHECK(recv(fd, buf, sizeof(buf), MSG_WAITALL) == sizeof(buf));
        CHECK(recv(fd, buf, 1, 0) == 0);
        for (unsigned i = 0; i < sizeof(buf); i++)
            ((volatile unsigned char *)buf)[i] = 0;
    }
    close(fd);
    int status;
    CHECK(!waitpid(pid, &status, WNOHANG));
    CHECK(!kill(pid, SIGKILL) && waitpid(pid, &status, 0) == pid);
    CHECK(!unlink(addr.sun_path));
    dprintf(1, "seeder trial %d done\n", mode);
}
void _start(void) {
    CHECK(getpid() > 1 && getppid() == 1 &&
          !mknod("/dev/hw_random", S_IFCHR | 0400, makedev(10, 183)));
#ifdef LOAD_RNG_CORE
    load_module("/rng-core.ko");
#endif
    CHECK(!chown("/dev/hw_random", AID, AID));
    int fd = open("/dev/hw_random", O_RDONLY);
    unsigned char b;
    CHECK(fd >= 0 && read(fd, &b, 1) == -1 && errno == ENODEV);
    close(fd);
#ifdef RK_RNG_FAULT
    load_module("/rk_rng_fault.ko");
    fd = open("/dev/hw_random", O_RDONLY);
    CHECK(fd >= 0 && read(fd, &b, 1) == -1 && errno == ENODEV);
    close(fd);
#endif
    trial(STOCK);
    trial(ABSENT);
    trial(LATE);
    trial(READY);
    _exit(0);
}
