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

// QEMU user networking supplies a lease on the isolated 10.0.2.0/24 LAN.
static int dhcp(int fd)
{
    struct ifreq req = {.ifr_name = "eth0"};
    CHECK(ioctl(fd, SIOCGIFHWADDR, &req) == 0);
    int yes = 1;
    CHECK(setsockopt(fd, SOL_SOCKET, SO_BROADCAST, &yes, sizeof(yes)) == 0);
    CHECK(setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, "eth0", 5) == 0);
    struct sockaddr_in local = {.sin_family = AF_INET, .sin_port = htons(68)};
    struct sockaddr_in dst = {.sin_family = AF_INET, .sin_port = htons(67),
                              .sin_addr.s_addr = INADDR_BROADCAST};
    CHECK(bind(fd, (void *)&local, sizeof(local)) == 0);
    unsigned char msg[300] = {1, 1, 6, 0, 'M', 'I', 'D', '4', 0, 0, 0x80,
                              [236] = 99, 130, 83, 99, 53, 1, 1, 255};
    memcpy(msg + 28, req.ifr_hwaddr.sa_data, 6);
    for (int step = 0; step < 2; step++) {
        unsigned char reply[1500];
        struct pollfd wait = {.fd = fd, .events = POLLIN};
        // The virtio link can drop the first broadcast while the carrier comes up.
        for (int attempt = 0; attempt < 4; attempt++) {
            CHECK(sendto(fd, msg, sizeof(msg), 0, (void *)&dst, sizeof(dst)) == sizeof(msg));
            int ready = poll(&wait, 1, 250 << attempt);
            CHECK(ready >= 0);
            if (ready) break;
        }
        CHECK(wait.revents & POLLIN);
        ssize_t size = recv(fd, reply, sizeof(reply), 0);
        CHECK(size >= 244 && reply[0] == 2 && !memcmp(reply + 4, msg + 4, 4));
        CHECK(!memcmp(reply + 28, msg + 28, 6) && !memcmp(reply + 236, msg + 236, 4));
        CHECK(reply[16] == 10 && reply[17] == 0 && reply[18] == 2 && reply[19] >= 15);
        int type = 0;
        const unsigned char *server = NULL;
        for (ssize_t i = 240; i < size && reply[i] != 255;) {
            unsigned code = reply[i++];
            if (!code) continue;
            CHECK(i < size);
            unsigned len = reply[i++];
            CHECK(i + len <= size);
            if (code == 53 && len == 1) type = reply[i];
            if (code == 54 && len == 4) server = reply + i;
            i += len;
        }
        CHECK(type == (step ? 5 : 2) && server);
        if (!step) {
            msg[242] = 3;
            msg[243] = 50;
            msg[244] = 4;
            memcpy(msg + 245, reply + 16, 4);
            msg[249] = 54;
            msg[250] = 4;
            memcpy(msg + 251, server, 4);
            msg[255] = 255;
        } else {
            CHECK(!memcmp(msg + 245, reply + 16, 4) && !memcmp(msg + 251, server, 4));
        }
    }
    struct sockaddr_in *address = (struct sockaddr_in *)&req.ifr_addr;
    address->sin_family = AF_INET;
    memcpy(&address->sin_addr, msg + 245, 4);
    CHECK(ioctl(fd, SIOCSIFADDR, &req) == 0);
    CHECK(ioctl(fd, SIOCGIFADDR, &req) == 0 && !memcmp(&address->sin_addr, msg + 245, 4));
    return 1;
}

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
    CHECK(dhcp(fd));
    close(fd);
    dprintf(1, "MIDB147PCE51: Android BPF maps, dual-stack TCP and isolated DHCP verified\n");
    return 1;
}
