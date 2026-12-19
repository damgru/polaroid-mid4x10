// QEMU only. No route to the host or internet is needed for these tests.
#include <arpa/inet.h>
#include <errno.h>
#if defined(COUNTER_TEST) || defined(WIFI_HWSIM)
#include <fcntl.h>
#include <sys/syscall.h>
#endif
#include <linux/netfilter_ipv4/ip_tables.h>
#include <linux/netfilter_ipv6/ip6_tables.h>
#include <linux/sockios.h>
#include <net/if.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/socket.h>
#include <unistd.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "Network failure line %d errno %d: %s\n", __LINE__, errno, #test); return 0; \
} } while (0)

extern int network_maps(void);

static int up(int fd, const char *name)
{
    struct ifreq req = {0};
    strlcpy(req.ifr_name, name, IFNAMSIZ);
    CHECK(ioctl(fd, SIOCGIFFLAGS, &req) == 0);
    req.ifr_flags |= IFF_UP;
    CHECK(ioctl(fd, SIOCSIFFLAGS, &req) == 0);
    return 1;
}

#ifdef WIFI_HWSIM
static int simulated_radios(int socket_fd)
{
    const char *modules[] = {"/ccm.ko", "/libarc4.ko", "/mac80211.ko", "/mac80211_hwsim.ko"};
    for (unsigned i = 0; i < 4; ++i) {
        int fd = open(modules[i], O_RDONLY | O_CLOEXEC);
        CHECK(fd >= 0);
        CHECK(syscall(__NR_finit_module, fd, i == 3 ? "radios=2" : "", 0) == 0);
        CHECK(close(fd) == 0);
    }
    const char *names[] = {"wlan0", "wlan1"};
    char phy[2][128] = {};
    for (unsigned i = 0; i < 2; ++i) {
        char path[64];
        snprintf(path, sizeof(path), "/sys/class/net/%s/phy80211", names[i]);
        ssize_t size = readlink(path, phy[i], sizeof(phy[i]) - 1);
        CHECK(size > 0 && size < sizeof(phy[i]) - 1);
        CHECK(up(socket_fd, names[i]));
        struct ifreq req = {0};
        strlcpy(req.ifr_name, names[i], IFNAMSIZ);
        CHECK(ioctl(socket_fd, SIOCGIFFLAGS, &req) == 0 && (req.ifr_flags & IFF_UP));
    }
    CHECK(strcmp(phy[0], phy[1]) != 0);
    dprintf(1, "Android ARM wlan0 and wlan1 active on distinct simulated PHYs\n");
    return 1;
}
#endif

static int filters(void)
{
    struct ipt_getinfo v4 = {.name = "filter"};
    struct ip6t_getinfo v6 = {.name = "filter"};
    socklen_t len = sizeof(v4);
    int fd = socket(AF_INET, SOCK_RAW, IPPROTO_RAW);
    CHECK(fd >= 0);
    CHECK(getsockopt(fd, IPPROTO_IP, IPT_SO_GET_INFO, &v4, &len) == 0);
    CHECK(len == sizeof(v4) && v4.num_entries >= 3);
    close(fd);
    fd = socket(AF_INET6, SOCK_RAW, IPPROTO_RAW);
    CHECK(fd >= 0);
    len = sizeof(v6);
    CHECK(getsockopt(fd, IPPROTO_IPV6, IP6T_SO_GET_INFO, &v6, &len) == 0);
    CHECK(len == sizeof(v6) && v6.num_entries >= 3);
    close(fd);
    return 1;
}

static int tcp(int family)
{
    struct sockaddr_in v4 = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    struct sockaddr_in6 v6 = {.sin6_family = AF_INET6, .sin6_addr = IN6ADDR_LOOPBACK_INIT};
    struct sockaddr *addr = family == AF_INET ? (void *)&v4 : (void *)&v6;
    socklen_t len = family == AF_INET ? sizeof(v4) : sizeof(v6);
    int listener = socket(family, SOCK_STREAM, 0), client = socket(family, SOCK_STREAM, 0);
    CHECK(listener >= 0 && client >= 0);
    CHECK(bind(listener, addr, len) == 0 && listen(listener, 1) == 0);
    CHECK(getsockname(listener, addr, &len) == 0 && connect(client, addr, len) == 0);
    int server = accept(listener, NULL, NULL);
    CHECK(server >= 0);
    const char request[] = "MID4X10";
    char received[sizeof(request)];
    CHECK(send(client, request, sizeof(request), 0) == sizeof(request));
    CHECK(recv(server, received, sizeof(received), MSG_WAITALL) == sizeof(received));
    CHECK(memcmp(request, received, sizeof(received)) == 0);
    close(server);
    close(listener);
    close(client);
    return 1;
}

#include "dhcp.h"

int network_ready(void)
{
    CHECK(mount("bpf", "/sys/fs/bpf", "bpf", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) == 0);
#ifdef COUNTER_TEST
    int module = open("/counter_test.ko", O_RDONLY | O_CLOEXEC);
    CHECK(module >= 0);
    CHECK(syscall(__NR_finit_module, module, "test_suite=test_bpf", 0) == 0);
    close(module);
#endif
    CHECK(network_maps());
    CHECK(filters());
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    CHECK(fd >= 0 && up(fd, "lo") && up(fd, "eth0"));
    CHECK(tcp(AF_INET) && tcp(AF_INET6));
#ifdef WIFI_HWSIM
    CHECK(simulated_radios(fd));
#endif
    CHECK(dhcp(fd, "eth0", NULL));
    close(fd);
    dprintf(1, "MIDB147PCE51: Android BPF maps, dual-stack TCP and isolated DHCP verified\n");
    return 1;
}
