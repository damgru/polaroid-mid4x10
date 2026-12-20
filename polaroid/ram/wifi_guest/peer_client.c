// Fixed HTTP client for the disposable two-radio VM. Always link with guard.c.
#include <arpa/inet.h>
#include <errno.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

static int link_address(const char *name, struct in6_addr *ip)
{
    struct ifaddrs *list;
    if (getifaddrs(&list)) return 0;
    int count = 0;
    for (struct ifaddrs *p = list; p; p = p->ifa_next) {
        if (!p->ifa_addr || p->ifa_addr->sa_family != AF_INET6 ||
            !p->ifa_name || strcmp(p->ifa_name, name)) continue;
        struct in6_addr addr = ((struct sockaddr_in6 *)p->ifa_addr)->sin6_addr;
        if (IN6_IS_ADDR_LINKLOCAL(&addr)) {
            *ip = addr;
            ++count;
        }
    }
    freeifaddrs(list);
    return count == 1;
}

// UDP connect selects a route in this UID's context without sending data.
static const char *path_check(const struct sockaddr_in6 *local, const struct sockaddr_in6 *remote)
{
    int fd = socket(AF_INET6, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return "socket-failed";
    const char *status = "bind-failed";
    if (!bind(fd, (const void *)local, sizeof(*local))) {
        if (!connect(fd, (const void *)remote, sizeof(*remote))) status = "present";
        else if (errno == EHOSTUNREACH || errno == ENETUNREACH) status = "unreachable";
        else if (errno == EPERM || errno == EACCES) status = "denied";
        else status = "unknown";
    }
    close(fd);
    return status;
}

int main(void)
{
    static const char request[] = "GET /mid4x10 HTTP/1.0\r\n\r\n";
    static const char expected[] = "HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n"
                                   "Content-Length: 8\r\nConnection: close\r\n\r\nmid4x10\n";
    unsigned index = if_nametoindex("wlan0");
    struct sockaddr_in6 local = {.sin6_family = AF_INET6, .sin6_scope_id = index};
    struct sockaddr_in6 remote = {.sin6_family = AF_INET6, .sin6_scope_id = index,
                                  .sin6_port = htons(18080)};
    struct in6_addr ap;
    if (!index || !link_address("wlan0", &local.sin6_addr) || !link_address("wlan1", &ap) ||
        inet_pton(AF_INET6, "fe80::15:b2ff:fe00:0", &remote.sin6_addr) != 1 ||
        IN6_ARE_ADDR_EQUAL(&remote.sin6_addr, &ap) ||
        IN6_ARE_ADDR_EQUAL(&remote.sin6_addr, &local.sin6_addr)) return 20;
    const char *status = path_check(&local, &remote);
    printf("peer-forward-%s\n", status);
    if (strcmp(status, "present")) return 21;

    int fd = socket(AF_INET6, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return 11;
    struct timeval limit = {.tv_sec = 10};
    if (setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof(limit)) ||
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof(limit)) ||
        setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, "wlan0", sizeof("wlan0")) ||
        bind(fd, (void *)&local, sizeof(local))) return 12;
    if (connect(fd, (void *)&remote, sizeof(remote))) return 13;
    if (send(fd, request, sizeof(request) - 1, MSG_NOSIGNAL) != sizeof(request) - 1) return 14;
    char data[sizeof(expected)];
    size_t used = 0;
    while (used < sizeof(data)) {
        ssize_t n = recv(fd, data + used, sizeof(data) - used, 0);
        if (n < 0) return 15;
        if (!n) break;
        used += (size_t)n;
    }
    close(fd);
    if (used != sizeof(expected) - 1 || memcmp(data, expected, used)) return 16;
    puts("peer-http-verified");
    return 0;
}
