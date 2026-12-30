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
#include "peer_http.h"

// Only emit fixed stage names and numeric errno. Keep successful stdout unchanged.
static int failure(int code, const char *stage, int error)
{
    printf("peer-error-%s-errno-%d\n", stage, error);
    return code;
}

static int link_address(const char *name, struct in6_addr *ip)
{
    struct ifaddrs *list;
    if (getifaddrs(&list)) return failure(20, "getifaddrs", errno);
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
    if (count != 1) {
        printf("peer-error-%s-linklocal-%s\n", name, count ? "multiple" : "missing");
        return 20;
    }
    return 0;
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
    int error = errno;
    close(fd);
    errno = error;
    return status;
}

int main(void)
{
    unsigned index = if_nametoindex("wlan0");
    struct sockaddr_in6 local = {.sin6_family = AF_INET6, .sin6_scope_id = index};
    struct sockaddr_in6 remote = {.sin6_family = AF_INET6, .sin6_scope_id = index,
                                  .sin6_port = htons(18080)};
    struct in6_addr ap;
    if (!index) return failure(20, "ifindex", errno);
    if (link_address("wlan0", &local.sin6_addr) || link_address("wlan1", &ap)) return 20;
    if (inet_pton(AF_INET6, "fe80::15:b2ff:fe00:0", &remote.sin6_addr) != 1 ||
        IN6_ARE_ADDR_EQUAL(&remote.sin6_addr, &ap) ||
        IN6_ARE_ADDR_EQUAL(&remote.sin6_addr, &local.sin6_addr)) {
        puts("peer-error-invalid-destination");
        return 20;
    }
    const char *status = path_check(&local, &remote);
    int error = errno;
    printf("peer-forward-%s\n", status);
    if (strcmp(status, "present")) return failure(21, "udp-route", error);

    for (size_t i = 0; i < EXCHANGE_COUNT; ++i) {
        const struct exchange *tx = &exchanges[i];
        size_t length = strlen(tx->request);
        int fd = socket(AF_INET6, SOCK_STREAM | SOCK_CLOEXEC, 0);
        if (fd < 0) return failure(11, "tcp-socket", errno);
        struct timeval limit = {.tv_sec = 10};
        if (setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof(limit)) ||
            setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof(limit)))
            return failure(12, "tcp-timeout-option", errno);
        if (setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, "wlan0", sizeof("wlan0")))
            return failure(12, "tcp-interface", errno);
        if (bind(fd, (void *)&local, sizeof(local))) return failure(12, "tcp-bind", errno);
        if (connect(fd, (void *)&remote, sizeof(remote))) return failure(13, "tcp-connect", errno);
        ssize_t sent = send(fd, tx->request, length, MSG_NOSIGNAL);
        if (sent != (ssize_t)length) return failure(14, "tcp-send", sent < 0 ? errno : 0);
        unsigned char data[2048];
        size_t used = 0;
        for (;;) {
            ssize_t n = recv(fd, data, sizeof(data), 0);
            if (n < 0) return failure(15, "tcp-recv", errno);
            if (!n) break;
            if ((size_t)n > tx->size - used || memcmp(data, tx->response + used, (size_t)n))
                return failure(16, "http-response", 0);
            used += (size_t)n;
        }
        close(fd);
        if (used != tx->size) {
            puts("peer-error-http-response");
            return 16;
        }
    }
#ifdef MID_WEBM
    puts("peer-webm-ranges-verified");
#endif
    puts("peer-http-verified");
    return 0;
}
