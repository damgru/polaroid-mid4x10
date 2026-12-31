// QEMU-only Android ARM probe. Exercise iptables-restore with no external interfaces.
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/netlink.h>
#include <net/if.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define CHECK(test) do { if (!(test)) { \
    printf("IDLETIMER FAIL line %d errno %d: %s\n", __LINE__, errno, #test); exit(1); \
} } while (0)
#define TIMER "/sys/class/xt_idletimer/timers/100"

static void rules(int ipv6, int add, const char *args, int expected)
{
    char input[512];
    const char *op = add ? "-A" : "-D";
    int n = snprintf(input, sizeof(input),
                     "*raw\n%s PREROUTING -i lo -j IDLETIMER --timeout 2 --label %s\nCOMMIT\n"
                     "*mangle\n%s POSTROUTING -o lo -j IDLETIMER --timeout 2 --label %s\nCOMMIT\n",
                     op, args, op, args);
    CHECK(n > 0 && (size_t)n < sizeof(input));
    int pipefd[2];
    CHECK(!pipe(pipefd));
    CHECK(write(pipefd[1], input, n) == n);
    close(pipefd[1]);
    pid_t pid = fork();
    CHECK(pid >= 0);
    if (!pid) {
        CHECK(dup2(pipefd[0], STDIN_FILENO) == STDIN_FILENO);
        if (pipefd[0] != STDIN_FILENO) close(pipefd[0]);
        execl("/system/bin/iptables", ipv6 ? "ip6tables-restore" : "iptables-restore",
              "--noflush", NULL);
        _exit(127);
    }
    close(pipefd[0]);
    int status;
    CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status));
    if (WEXITSTATUS(status) != expected) {
        printf("IDLETIMER FAIL IPv%d %s --label %s returned %d (expected %d)\n",
               ipv6 ? 6 : 4, op, args, WEXITSTATUS(status), expected);
        exit(1);
    }
}

static void restore(int ipv6, int add, int notify)
{
    rules(ipv6, add, notify ? "100 --send_nl_msg" : "100", 0);
}

static long long now(void)
{
    struct timespec t;
    CHECK(!clock_gettime(CLOCK_BOOTTIME, &t));
    return t.tv_sec * 1000000000LL + t.tv_nsec;
}

// Uevents are NUL-delimited strings. Reject duplicates of the fields under test.
static const char *field(const char *data, size_t size, const char *key)
{
    const char *value = NULL;
    for (size_t i = 0; i < size; i += strlen(data + i) + 1) {
        if (!strncmp(data + i, key, strlen(key))) {
            CHECK(!value);
            value = data + i + strlen(key);
        }
    }
    return value;
}

static long long expect(int fd, const char *state, long long since)
{
    long long deadline = now() + (state ? 8000000000LL : 3000000000LL);
    for (;;) {
        struct pollfd p = {.fd = fd, .events = POLLIN};
        long long left = deadline - now();
        if (left <= 0 || !poll(&p, 1, (int)(left / 1000000) + 1)) {
            CHECK(!state);
            return 0;
        }
        CHECK(p.revents == POLLIN);
        char buf[8192];
        struct sockaddr_nl src = {};
        socklen_t len = sizeof(src);
        ssize_t n = recvfrom(fd, buf, sizeof(buf), MSG_TRUNC, (void *)&src, &len);
        CHECK(n > 0 && (size_t)n <= sizeof(buf) && !buf[n - 1]);
        CHECK(len == sizeof(src) && src.nl_pid == 0);
        const char *subsystem = field(buf, n, "SUBSYSTEM=");
        const char *action = field(buf, n, "ACTION=");
        if (!subsystem || strcmp(subsystem, "xt_idletimer") || !action || strcmp(action, "change"))
            continue;
        const char *label = field(buf, n, "INTERFACE=");
        const char *actual = field(buf, n, "STATE=");
        const char *stamp = field(buf, n, "TIME_NS=");
        CHECK(state && label && !strcmp(label, "100") && actual && !strcmp(actual, state));
        CHECK(stamp && *stamp && !stamp[strspn(stamp, "0123456789")]);
        char *end;
        errno = 0;
        long long t = strtoll(stamp, &end, 10);
        CHECK(!errno && !*end && t > since && t <= now());
        if (!strcmp(state, "active")) {
            const char *uid = field(buf, n, "UID=");
            CHECK(uid && !strcmp(uid, "2000"));
        }
        return t;
    }
}

static void traffic(int family)
{
    struct sockaddr_in v4 = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    struct sockaddr_in6 v6 = {.sin6_family = AF_INET6, .sin6_addr = IN6ADDR_LOOPBACK_INIT};
    struct sockaddr *addr = family == AF_INET ? (void *)&v4 : (void *)&v6;
    socklen_t len = family == AF_INET ? sizeof(v4) : sizeof(v6);
    int rx = socket(family, SOCK_DGRAM, 0);
    CHECK(rx >= 0 && !bind(rx, addr, len) && !getsockname(rx, addr, &len));
    pid_t pid = fork();
    CHECK(pid >= 0);
    if (!pid) {
        CHECK(!setgid(2000) && !setuid(2000));
        int tx = socket(family, SOCK_DGRAM, 0);
        CHECK(tx >= 0 && sendto(tx, "x", 1, 0, addr, len) == 1);
        _exit(0);
    }
    int status;
    CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && !WEXITSTATUS(status));
    char data[2];
    CHECK(recv(rx, data, sizeof(data), MSG_DONTWAIT) == 1 && data[0] == 'x');
    close(rx);
}

int main(void)
{
    setbuf(stdout, NULL);
    char model[32];
    int fd = open("/sys/firmware/devicetree/base/model", O_RDONLY | O_CLOEXEC);
    CHECK(getppid() == 1 && getuid() == 0 && !access("/idletimer-guest", F_OK) &&
          read(fd, model, sizeof(model)) == sizeof("linux,dummy-virt") &&
          !memcmp(model, "linux,dummy-virt", sizeof("linux,dummy-virt")));
    close(fd);
    fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    struct ifreq r = {.ifr_name = "lo"};
    CHECK(fd >= 0 && !ioctl(fd, SIOCGIFFLAGS, &r));
    r.ifr_flags |= IFF_UP;
    CHECK(!ioctl(fd, SIOCSIFFLAGS, &r));
    close(fd);
    fd = socket(AF_NETLINK, SOCK_DGRAM | SOCK_CLOEXEC, NETLINK_KOBJECT_UEVENT);
    struct sockaddr_nl nl = {.nl_family = AF_NETLINK, .nl_groups = 1};
    CHECK(fd >= 0 && !bind(fd, (void *)&nl, sizeof(nl)));
    restore(0, 1, 0);
    CHECK(!access(TIMER, R_OK));
    traffic(AF_INET);
    expect(fd, NULL, 0);
    restore(0, 0, 0);
    CHECK(access(TIMER, F_OK) && errno == ENOENT);
    puts("IDLETIMER plain control passed");
    // These are valid xtables arguments. The kernel should reject them at COMMIT.
    puts("IDLETIMER expecting two rejected rules");
    rules(0, 1, "invalid --send_nl_msg", 1);
    rules(0, 1, "100 --send_nl_msg --alarm", 1);
    CHECK(access(TIMER, F_OK) && errno == ENOENT);
    long long start = now();
    restore(0, 1, 1);
    restore(1, 1, 1);
    CHECK(!access(TIMER, R_OK));
    puts("IDLETIMER notification rules installed, expecting plain label conflict");
    rules(0, 1, "100", 1);
    long long idle = expect(fd, "idle", start);
    CHECK(idle - start >= 1900000000LL);
    traffic(AF_INET);
    long long active = expect(fd, "active", idle);
    puts("IDLETIMER IPv4 idle to active verified");
    // More traffic while active must rearm, without a second active event.
    traffic(AF_INET);
    idle = expect(fd, "idle", active);
    CHECK(idle - active >= 1900000000LL);
    restore(0, 0, 1);
    CHECK(!access(TIMER, R_OK));
    traffic(AF_INET6);
    expect(fd, "active", idle);
    puts("IDLETIMER IPv6 shared timer verified");
    restore(1, 0, 1);
    CHECK(access(TIMER, F_OK) && errno == ENOENT);
    traffic(AF_INET6);
    expect(fd, NULL, 0);
    close(fd);
    puts("IDLETIMER PASS");
    return 0;
}
