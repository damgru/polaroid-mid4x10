// QEMU-only test of Android's named global alert, with loopback traffic only.
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/netfilter.h>
#include <linux/netlink.h>
#include <net/if.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#define CHECK(test) do { if (!(test)) { \
    printf("QUOTA2 FAIL line %d errno %d: %s\n", __LINE__, errno, #test); exit(1); \
} } while (0)
#define COUNTER "/proc/net/xt_quota/globalAlert"
#define INITIAL 2097152

static void rule(int family, int add)
{
    char input[160];
    int n = snprintf(input, sizeof(input),
                     "*filter\n%s OUTPUT -o lo -m quota2 ! --quota %d --name globalAlert\nCOMMIT\n",
                     add ? "-I" : "-D", INITIAL);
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
        execl("/system/bin/iptables", family == AF_INET6 ? "ip6tables-restore" : "iptables-restore",
              "--noflush", NULL);
        _exit(127);
    }
    close(pipefd[0]);
    int status;
    CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && !WEXITSTATUS(status));
}

static void remaining(unsigned bytes)
{
    int fd = open(COUNTER, O_RDONLY | O_CLOEXEC);
    char expected[32], actual[32];
    int n = snprintf(expected, sizeof(expected), "%u\n", bytes);
    CHECK(fd >= 0 && read(fd, actual, sizeof(actual)) == n && !memcmp(actual, expected, n));
    CHECK(read(fd, actual, sizeof(actual)) == 0);
    close(fd);
}

static void rearm(unsigned bytes)
{
    int fd = open(COUNTER, O_WRONLY | O_TRUNC | O_CLOEXEC);
    char data[32];
    int n = snprintf(data, sizeof(data), "%u\n", bytes);
    CHECK(fd >= 0 && write(fd, data, n) == n && !close(fd));
    remaining(bytes);
}

static void traffic(int family)
{
    struct sockaddr_in v4 = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    struct sockaddr_in6 v6 = {.sin6_family = AF_INET6, .sin6_addr = IN6ADDR_LOOPBACK_INIT};
    struct sockaddr *addr = family == AF_INET ? (void *)&v4 : (void *)&v6;
    socklen_t len = family == AF_INET ? sizeof(v4) : sizeof(v6);
    int rx = socket(family, SOCK_DGRAM, 0);
    int tx = socket(family, SOCK_DGRAM, 0);
    CHECK(rx >= 0 && !bind(rx, addr, len) && !getsockname(rx, addr, &len));
    CHECK(tx >= 0 && sendto(tx, "x", 1, 0, addr, len) == 1);
    char data[2];
    CHECK(recv(rx, data, sizeof(data), MSG_DONTWAIT) == 1 && data[0] == 'x');
    close(tx);
    close(rx);
}

// Android 17 NetlinkEvent::parseUlogPacketMessage expects the 64-bit wire
// layout even when both the application and the kernel are 32-bit.
struct qlog {
    uint64_t mark;
    int64_t seconds, micros;
    uint32_t hook;
    char input[IFNAMSIZ], output[IFNAMSIZ];
    uint64_t length;
    char prefix[32];
    uint8_t mac_length, mac[80];
};
_Static_assert(sizeof(struct qlog) == 192, "AOSP QLOG payload");

int decode_alert(char *data, int length);

static void alert(int fd, int expected)
{
    struct pollfd p = {.fd = fd, .events = POLLIN};
    CHECK(poll(&p, 1, expected ? 3000 : 200) == expected);
    if (!expected) return;
    CHECK(p.revents == POLLIN);
    struct sockaddr_nl src = {};
    socklen_t len = sizeof(src);
    struct {
        struct nlmsghdr header;
        struct qlog event;
    } message;
    ssize_t n = recvfrom(fd, &message, sizeof(message), MSG_TRUNC, (void *)&src, &len);
    printf("QUOTA2 NFLOG datagram %zd bytes\n", n);
    CHECK(n > 0 && (size_t)n <= sizeof(message) && len == sizeof(src));
    CHECK(decode_alert((char *)&message, n));
    puts("QUOTA2 libsysutils decoded globalAlert on lo");
    CHECK(n == NLMSG_LENGTH(sizeof(struct qlog)));
    CHECK(src.nl_pid == 0 && src.nl_groups == 1);
    CHECK(message.header.nlmsg_type == 112 && message.header.nlmsg_len == (unsigned)n);
    CHECK(message.event.hook == NF_INET_LOCAL_OUT && !message.event.input[0]);
    CHECK(!memcmp(message.event.output, "lo", sizeof("lo")));
    CHECK(!memcmp(message.event.prefix, "globalAlert", sizeof("globalAlert")));
}

int main(void)
{
    setbuf(stdout, NULL);
    char model[32];
    int fd = open("/sys/firmware/devicetree/base/model", O_RDONLY | O_CLOEXEC);
    CHECK(getppid() == 1 && getuid() == 0 && !access("/quota2-guest", F_OK) &&
          read(fd, model, sizeof(model)) == sizeof("linux,dummy-virt") &&
          !memcmp(model, "linux,dummy-virt", sizeof("linux,dummy-virt")));
    close(fd);
    fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    struct ifreq r = {.ifr_name = "lo"};
    CHECK(fd >= 0 && !ioctl(fd, SIOCGIFFLAGS, &r));
    r.ifr_flags |= IFF_UP;
    CHECK(!ioctl(fd, SIOCSIFFLAGS, &r));
    close(fd);
    fd = socket(AF_NETLINK, SOCK_DGRAM | SOCK_CLOEXEC, NETLINK_NFLOG);
    struct sockaddr_nl nl = {.nl_family = AF_NETLINK, .nl_groups = 1};
    CHECK(fd >= 0 && !bind(fd, (void *)&nl, sizeof(nl)));
    CHECK(access(COUNTER, F_OK) && errno == ENOENT);
    rule(AF_INET, 1);
    remaining(INITIAL);
    traffic(AF_INET);
    remaining(INITIAL - 29); // IPv4 header, UDP header, one payload byte.
    rule(AF_INET6, 1);
    remaining(INITIAL - 29);
    traffic(AF_INET6);
    remaining(INITIAL - 29 - 49);
    alert(fd, 0);
    puts("QUOTA2 IPv4 and IPv6 share globalAlert");

    rearm(29);
    traffic(AF_INET);
    remaining(0);
    alert(fd, 1);
    traffic(AF_INET6);
    remaining(0);
    alert(fd, 0);
    puts("QUOTA2 exact threshold signalled once");

    rearm(48);
    rule(AF_INET, 0);
    traffic(AF_INET);
    remaining(48);
    traffic(AF_INET6);
    remaining(0);
    alert(fd, 1);
    rule(AF_INET6, 0);
    CHECK(access(COUNTER, F_OK) && errno == ENOENT);
    traffic(AF_INET6);
    alert(fd, 0);
    close(fd);
    puts("QUOTA2 PASS");
    return 0;
}
