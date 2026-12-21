// Diskless ARM guest only. No output bytes leave this private test.
#include "jitterentropy.h"
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#define CHECK(x)                                                                                   \
    do {                                                                                           \
        if (!(x)) {                                                                                \
            dprintf(1, "jitter failed line %d errno %d\n", __LINE__, errno);                       \
            _exit(1);                                                                              \
        }                                                                                          \
    } while (0)
#define SEEDER "/system/bin/prng_seeder"
#define SOURCE "/dev/jitter-test"
#define AID 1092

static void wipe(void *data, size_t size) {
    volatile unsigned char *p = data;
    while (size--)
        *p++ = 0;
}

static void supply(struct rand_data *collector, int fd, struct pollfd *client, unsigned index) {
    char sample[192];
    ssize_t n = jent_read_entropy(collector, sample, sizeof(sample));
    CHECK(n == sizeof(sample));
    CHECK(write(fd, sample, 191) == 191);
    CHECK(poll(client, 1, 250) == 0);
    int pending;
    CHECK(!ioctl(fd, FIONREAD, &pending) && !pending);
    dprintf(1, "jitter partial client=%u consumed=191\n", index);
    if (index != 513)
        CHECK(write(fd, sample + 191, 1) == 1);
    wipe(sample, sizeof(sample));
}

void _start(void) {
    CHECK(getpid() > 1 && getppid() == 1 && !getuid());
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = "/dev/socket/prng_seeder"};
    int listener = socket(AF_UNIX, SOCK_STREAM, 0);
    CHECK(listener >= 0 && !bind(listener, (void *)&addr, sizeof(addr)) && !listen(listener, 4));
    CHECK(!chown(addr.sun_path, AID, AID) && !chmod(addr.sun_path, 0600));
    CHECK(!mkfifo(SOURCE, 0600) && !chown(SOURCE, AID, AID));
    struct rlimit limit = {65536, 65536};
    CHECK(!setrlimit(RLIMIT_MEMLOCK, &limit));
    CHECK(!setgroups(0, NULL) && !setgid(AID) && !setuid(AID));
    int fifo = open(SOURCE, O_RDWR | O_CLOEXEC | O_NONBLOCK);
    CHECK(fifo >= 0);
    pid_t pid = fork();
    CHECK(pid >= 0);
    if (!pid) {
        char env[64];
        snprintf(env, sizeof(env), "ANDROID_SOCKET_prng_seeder=%d", listener);
        char *argv[] = {SEEDER,         "--source", SOURCE,
                        "--timeout-ms", WAIT_MS,    "--retry-interval-ms",
                        RETRY_MS,       NULL};
        char *envp[] = {env, NULL};
        execve(SEEDER, argv, envp);
        _exit(2);
    }
    close(listener);
    unsigned int flags = JENT_DISABLE_INTERNAL_TIMER | JENT_FORCE_FIPS | JENT_MAX_MEMSIZE_32kB;
    CHECK(!jent_entropy_init_ex(3, flags));
    struct rand_data *collector = jent_entropy_collector_alloc(3, flags);
    CHECK(collector);
    for (unsigned int i = 0; i < 513; i++) {
        int fd = socket(AF_UNIX, SOCK_STREAM, 0);
        CHECK(fd >= 0 && !connect(fd, (void *)&addr, sizeof(addr)));
        struct pollfd p = {fd, POLLIN, 0};
        if (i % 256 == 0) {
            CHECK(poll(&p, 1, 250) == 0);
            dprintf(1, "jitter waiting client=%u\n", i + 1);
            supply(collector, fifo, &p, i + 1);
            if (i == 512) {
                close(fifo);
                CHECK(poll(&p, 1, 5000) == 1 && (p.revents & POLLHUP));
                unsigned char sentinel;
                ssize_t n = recv(fd, &sentinel, 1, MSG_DONTWAIT);
                CHECK(n == 0 || (n == -1 && errno == ECONNRESET));
                close(fd);
                break;
            }
        }
        CHECK(poll(&p, 1, 5000) == 1);
        unsigned char buf[496];
        ssize_t n = recv(fd, buf, sizeof(buf), MSG_WAITALL);
        wipe(buf, sizeof(buf));
        CHECK(n == sizeof(buf) && recv(fd, buf, 1, 0) == 0);
        close(fd);
        int pending;
        CHECK(!ioctl(fifo, FIONREAD, &pending) && !pending);
        if (i == 0 || i == 255 || i == 256 || i == 511)
            dprintf(1, "jitter served client=%u bytes=496\n", i + 1);
    }
    jent_entropy_collector_free(collector);
    int status;
    CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 255);
    dprintf(1, "jitter rejected client=513 exit=255\n");
    _exit(0);
}
