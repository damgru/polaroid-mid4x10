// Diskless ARM guest only. Queue requests before exec, then across two reseeds.
#include <errno.h>
#include <grp.h>
#include <signal.h>
#include <stdio.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) { dprintf(1, "queue failed %d errno %d\n", __LINE__, errno); _exit(1); } } while (0)
#define SEEDER "/system/bin/prng_seeder"
enum { AID = 1092, WIDTH = 16 };
static const struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = "/dev/socket/prng_seeder"};

static void enqueue(int *clients, int count) {
    for (int i = 0; i < count; ++i) {
        clients[i] = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        CHECK(clients[i] >= 0 && !connect(clients[i], (const void *)&addr, sizeof(addr)));
    }
}

static void drain(int *clients, int count) {
    for (int i = 0; i < count; ++i) {
        unsigned char data[496];
        CHECK(recv(clients[i], data, sizeof(data), MSG_WAITALL) == sizeof(data));
        CHECK(read(clients[i], data, 1) == 0);
        volatile unsigned char *p = data;
        for (size_t j = 0; j < sizeof(data); ++j) p[j] = 0;
        CHECK(!close(clients[i]));
    }
}

void _start(void) {
    CHECK(getpid() > 1 && getppid() == 1 && !getuid());
    int listener = socket(AF_UNIX, SOCK_STREAM, 0);
    CHECK(listener >= 0 && !bind(listener, (const void *)&addr, sizeof(addr)));
    CHECK(!chown(addr.sun_path, AID, AID) && !chmod(addr.sun_path, 0666) && !listen(listener, 1 << 30));
    struct rlimit limit = {65536, 65536};
    CHECK(!setrlimit(RLIMIT_MEMLOCK, &limit));
    CHECK(!setgroups(0, NULL) && !setgid(AID) && !setuid(AID));
    int clients[WIDTH];
    enqueue(clients, WIDTH);
    dprintf(1, "queue pending before exec=16\n");
    pid_t pid = fork();
    CHECK(pid >= 0);
    if (!pid) {
        char env[64];
        snprintf(env, sizeof(env), "ANDROID_SOCKET_prng_seeder=%d", listener);
        char *argv[] = {SEEDER, "--source", "qemu-jitter", NULL};
        char *envp[] = {env, NULL};
        execve(SEEDER, argv, envp);
        _exit(2);
    }
    CHECK(!close(listener));
    drain(clients, WIDTH);
    dprintf(1, "queue startup complete=16\n");
    for (int i = 1; i < 32; ++i) {
        enqueue(clients, WIDTH);
        drain(clients, WIDTH);
    }
    enqueue(clients, 1);
    drain(clients, 1);
    int status;
    CHECK(!kill(pid, SIGKILL) && waitpid(pid, &status, 0) == pid);
    CHECK(WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL);
    dprintf(1, "queue complete=513 bytes=496 EOF each\n");
    _exit(0);
}
