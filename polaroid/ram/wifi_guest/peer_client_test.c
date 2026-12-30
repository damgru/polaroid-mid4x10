// Host only. Stub all networking calls so no network or VM is needed.
#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

static int fault, calls;
static char output[256];

static int fail(int id, int err)
{
    if (fault != id) return 0;
    errno = err;
    return -1;
}

static int addresses(struct ifaddrs **list)
{
    static struct sockaddr_in6 sta = {.sin6_family = AF_INET6}, ap = {.sin6_family = AF_INET6};
    static struct ifaddrs b = {.ifa_name = "wlan1", .ifa_addr = (void *)&ap};
    static struct ifaddrs a = {.ifa_name = "wlan0", .ifa_addr = (void *)&sta, .ifa_next = &b};
    assert(inet_pton(AF_INET6, fault == 3 ? "::1" : "fe80::a", &sta.sin6_addr) == 1);
    assert(inet_pton(AF_INET6, fault == 4 ? "::1" : fault == 5 ? "fe80::15:b2ff:fe00:0" :
                     "fe80::b", &ap.sin6_addr) == 1);
    b.ifa_name = fault == 6 ? "wlan0" : "wlan1";
    *list = &a;
    return fail(2, EACCES);
}

static int open_socket(int family, int type, int protocol)
{
    assert(family == AF_INET6 && protocol == 0);
    if (type == (SOCK_DGRAM | SOCK_CLOEXEC)) return fail(7, EACCES) ? -1 : 42;
    assert(type == (SOCK_STREAM | SOCK_CLOEXEC));
    return fail(10, EPERM) ? -1 : 43;
}

static int address_op(int fd, const struct sockaddr_in6 *s, socklen_t len, int remote)
{
    assert((fd == 42 || fd == 43) && len == sizeof(*s) && s->sin6_scope_id == 8);
    assert(IN6_IS_ADDR_LINKLOCAL(&s->sin6_addr) && ntohs(s->sin6_port) == (remote ? 18080 : 0));
    if (fd == 42) return remote ? fail(9, ENETUNREACH) : fail(8, EADDRNOTAVAIL);
    return remote ? fail(14, ETIMEDOUT) : fail(13, EADDRNOTAVAIL);
}

static int option(int fd, int level, int name, const void *value, socklen_t len)
{
    assert(fd == 43 && level == SOL_SOCKET);
    if (name == SO_BINDTODEVICE) {
        assert(len == sizeof("wlan0") && !strcmp(value, "wlan0"));
        return fail(12, EPERM);
    }
    assert(name == SO_SNDTIMEO || name == SO_RCVTIMEO);
    return fail(11, EINVAL);
}

static ssize_t reply(int fd, void *data, size_t size, int flags)
{
    const char response[] = "HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n"
                            "Content-Length: 8\r\nConnection: close\r\n\r\nmid4x10\n";
    assert(fd == 43 && !flags);
    if (fail(16, EAGAIN)) return -1;
    size_t total = sizeof(response) - 1 + (fault == 17) - (fault == 18);
    size_t offset = calls++ * 7;
    if (offset >= total) return 0;
    size_t chunk = total - offset < 7 ? total - offset : 7;
    assert(size >= chunk);
    memcpy(data, response + offset, chunk);
    if (fault == 19 && offset == 7) ((char *)data)[0] ^= 1;
    return (ssize_t)chunk;
}

#define if_nametoindex(name) (fail(1, ENODEV) ? 0u : 8u)
#define getifaddrs addresses
#define freeifaddrs(list) ((void)(list))
#define socket open_socket
#define bind(fd,addr,len) address_op(fd,addr,len,0)
#define connect(fd,addr,len) address_op(fd,addr,len,1)
#define setsockopt option
#define send(fd,msg,n,flags) (fail(15, EPIPE) ? -1 : (ssize_t)(n))
#define recv reply
#define close(fd) ((void)(errno = EBADF))
#define printf(...) snprintf(output + strlen(output), sizeof(output) - strlen(output), __VA_ARGS__)
#define puts(msg) printf("%s\n", msg)
#define main run
#include "peer_client.c"
#undef main

int main(void)
{
    const char *success = "peer-forward-present\npeer-http-verified\n";
    const char *expected[] = {
        success, "ifindex-errno-", "getifaddrs-errno-", "wlan0-linklocal-missing",
        "wlan1-linklocal-missing", "invalid-destination", "wlan0-linklocal-multiple",
        "forward-socket-failed", "forward-bind-failed", "forward-unreachable", "tcp-socket-errno-",
        "tcp-timeout-option-errno-", "tcp-interface-errno-", "tcp-bind-errno-", "tcp-connect-errno-",
        "tcp-send-errno-", "tcp-recv-errno-", "http-response", "http-response", "http-response"
    };
    const int codes[] = {0,20,20,20,20,20,20,21,21,21,11,12,12,12,13,14,15,16,16,16};
    for (fault = 0; fault < 20; ++fault) {
        output[0] = 0;
        calls = 0;
        assert(run() == codes[fault]);
        assert(strstr(output, expected[fault]) && !strstr(output, "fe80"));
        if (!fault) assert(!strcmp(output, success));
        else assert(!strstr(output, "peer-http-verified"));
        if (fault == 9) {
            char marker[64];
            snprintf(marker, sizeof(marker), "peer-error-udp-route-errno-%d\n", ENETUNREACH);
            assert(strstr(output, marker));
        }
    }
}
