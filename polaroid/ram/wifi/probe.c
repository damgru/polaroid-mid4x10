// Diskless QEMU only. Two simulated radios, no physical uplink.
#include <arpa/inet.h>
#include <linux/nl80211.h>
#include <netlink/genl/ctrl.h>
#include <netlink/genl/genl.h>
#include <sched.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <linux/if_packet.h>
#include <net/if.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

#include <errno.h>
#include <sys/wait.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "Network failure line %d errno %d: %s\n", __LINE__, errno, #test); return 0; \
} } while (0)

#include "../dhcp.h"

static pid_t start_server(void)
{
    pid_t pid = fork();
    if (pid == 0) {
        execl("/system/bin/dnsmasq", "dnsmasq", "--no-daemon", "--conf-file=",
              "--port=0", "--no-resolv", "--no-hosts", "--interface=wlan0",
              "--no-ping", "--dhcp-authoritative", "--dhcp-leasefile=/leases",
              "--dhcp-range=192.0.2.2,192.0.2.2,255.255.255.0,1h", NULL);
        perror("dnsmasq");
        _exit(1);
    }
    return pid;
}

static int start(char *dev, char *cfg)
{
    pid_t pid = fork();
    if (pid == 0) {
        execl("/system/bin/wpa", "wpa", "-Dnl80211", "-i", dev, "-c", cfg, NULL);
        perror("exec");
        _exit(1);
    }
    return pid > 0;
}

static int radio(char *name, struct sockaddr_ll *addr)
{
    struct ifreq req = {0};
    int fd = socket(AF_PACKET, SOCK_DGRAM | SOCK_CLOEXEC, htons(0x88b5));
    strlcpy(req.ifr_name, name, IFNAMSIZ);
    addr->sll_family = AF_PACKET;
    addr->sll_protocol = htons(0x88b5);
    addr->sll_ifindex = if_nametoindex(name);
    addr->sll_halen = 6;
    if (!addr->sll_ifindex || ioctl(fd, SIOCGIFHWADDR, &req) ||
        bind(fd, (void *)addr, sizeof(*addr))) {
        perror("bind");
        return -1;
    }
    memcpy(addr->sll_addr, req.ifr_hwaddr.sa_data, 6);
    return fd;
}

static int transfer(int src, int dst, struct sockaddr_ll from, struct sockaddr_ll to, char *data)
{
    struct sockaddr_ll observed = {0};
    socklen_t len = sizeof(observed);
    char buf[128];
    struct pollfd wait = {.fd = dst, .events = POLLIN};
    int n = strlen(data);
    int via = to.sll_ifindex;
    to.sll_ifindex = from.sll_ifindex;
    if (sendto(src, data, n, 0, (void *)&to, sizeof(to)) != n || poll(&wait, 1, 400) <= 0)
        return 0;
    int got = recvfrom(dst, buf, sizeof(buf), 0, (void *)&observed, &len);
    if (got != n || memcmp(data, buf, n) || observed.sll_ifindex != via ||
        observed.sll_pkttype != PACKET_HOST || observed.sll_halen != 6 ||
        memcmp(observed.sll_addr, from.sll_addr, 6))
        return 0;
    printf("RX verified %s via %d\n", data, via);
    return 1;
}

static int split_radios(int target)
{
    struct nl_sock *nl = nl_socket_alloc();
    if (!nl || genl_connect(nl) < 0)
        return 0;
    int family = genl_ctrl_resolve(nl, "nl80211");
    struct nl_msg *msg = nlmsg_alloc();
    if (family < 0 || !msg ||
        !genlmsg_put(msg, NL_AUTO_PORT, NL_AUTO_SEQ, family, 0, NLM_F_REQUEST,
                     NL80211_CMD_SET_WIPHY_NETNS, 0) ||
        nla_put_u32(msg, NL80211_ATTR_WIPHY, 1) ||
        nla_put_u32(msg, NL80211_ATTR_NETNS_FD, target))
        return 0;
    int result = nl_send_sync(nl, msg);
    nl_socket_free(nl);
    if (result)
        fprintf(stderr, "move phy1: %s\n", nl_geterror(result));
    return result == 0;
}

static int udp(const char *dev, struct sockaddr_in *address, const char *ip)
{
    struct ifreq req = {0};
    strlcpy(req.ifr_name, dev, IFNAMSIZ);
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    address->sin_family = AF_INET;
    if (ip)
        address->sin_addr.s_addr = inet_addr(ip);
    memcpy(&req.ifr_addr, address, sizeof(*address));
    if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, dev, strlen(dev) + 1) ||
        (ip && ioctl(fd, SIOCSIFADDR, &req)))
        return -1;
    struct sockaddr_in mask = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(0xffffff00)};
    memcpy(&req.ifr_netmask, &mask, sizeof(mask));
    address->sin_port = htons(3126);
    if (ioctl(fd, SIOCSIFNETMASK, &req) || bind(fd, (void *)address, sizeof(*address)))
        return -1;
    return fd;
}

static int datagram(int src, int dst, struct sockaddr_in from, struct sockaddr_in to, char *data)
{
    struct sockaddr_in observed = {0};
    socklen_t len = sizeof(observed);
    char buf[128];
    struct pollfd wait = {.fd = dst, .events = POLLIN};
    int n = strlen(data);
    if (sendto(src, data, n, 0, (void *)&to, sizeof(to)) != n || poll(&wait, 1, 2000) <= 0)
        return 0;
    int got = recvfrom(dst, buf, sizeof(buf), 0, (void *)&observed, &len);
    if (got != n || memcmp(data, buf, n) || observed.sin_family != AF_INET ||
        observed.sin_addr.s_addr != from.sin_addr.s_addr || observed.sin_port != from.sin_port)
        return 0;
    printf("IPv4 UDP verified %s from %s:%d\n", data, inet_ntoa(observed.sin_addr),
           ntohs(observed.sin_port));
    return 1;
}

int main(void)
{
    setbuf(stdout, NULL);
    const char *names[] = {"/libarc4.ko", "/mac80211.ko", "/mac80211_hwsim.ko"};
    for (int i = 0; i < 3; i++) {
        int fd = open(names[i], O_RDONLY | O_CLOEXEC);
        if (fd < 0 || syscall(__NR_finit_module, fd, i == 2 ? "radios=2" : "", 0)) {
            perror(names[i]);
            return 1;
        }
        close(fd);
    }
    // Keep hwsim radios in the same simulated medium but move phy1 into
    // a separate IPv4 stack before association. Sockets retain their own
    // network namespace across setns(), even for a single test process.
    int parent = open("/proc/self/ns/net", O_RDONLY | O_CLOEXEC);
    if (parent < 0 || unshare(CLONE_NEWNET)) {
        perror("unshare");
        return 1;
    }
    int child = open("/proc/self/ns/net", O_RDONLY | O_CLOEXEC);
    struct stat one, two;
    if (child < 0 || fstat(parent, &one) || fstat(child, &two) || one.st_ino == two.st_ino ||
        setns(parent, CLONE_NEWNET) || !split_radios(child) ||
        !if_nametoindex("wlan0") || if_nametoindex("wlan1")) {
        perror("split radios");
        return 1;
    }
    if (!start("wlan0", "/ap.conf"))
        return 1;
    sleep(2);
    struct sockaddr_ll a = {0}, b = {0};
    int ap = radio("wlan0", &a);
    if (setns(child, CLONE_NEWNET) || if_nametoindex("wlan0") || !if_nametoindex("wlan1")) {
        perror("enter station netns");
        return 1;
    }
    puts("Separate network namespaces verified");
    if (!start("wlan1", "/sta.conf"))
        return 1;
    sleep(1);
    int sta = radio("wlan1", &b), ok = 0;
    for (int i = 0; i < 42 && ap >= 0 && sta >= 0; i++) {
        char ping[64], pong[64];
        sprintf(ping, "station-to-access-point-%d", i);
        sprintf(pong, "access-point-to-station-%d", i);
        if (transfer(sta, ap, b, a, ping) && transfer(ap, sta, a, b, pong)) {
            ok = 1;
            break;
        }
        usleep(200000);
    }
    if (!ok)
        return 1;
    struct sockaddr_in ap_ip = {0}, sta_ip = {0};
    if (setns(parent, CLONE_NEWNET) || !if_nametoindex("wlan0") || if_nametoindex("wlan1"))
        return 1;
    int server = udp("wlan0", &ap_ip, "192.0.2.1");
    if (server < 0)
        return 1;
    pid_t daemon = start_server();
    if (daemon < 0 || setns(child, CLONE_NEWNET))
        return 1;
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    struct ifreq before = {.ifr_name = "wlan1"};
    if (fd < 0 || !ioctl(fd, SIOCGIFADDR, &before) || errno != EADDRNOTAVAIL ||
        !dhcp(fd, "wlan1", &sta_ip.sin_addr))
        return 1;
    close(fd);
    int client = udp("wlan1", &sta_ip, NULL);
    if (client < 0 || waitpid(daemon, NULL, WNOHANG) != 0)
        return 1;
    ok = datagram(client, server, sta_ip, ap_ip, "sta-to-ap") &&
         datagram(server, client, ap_ip, sta_ip, "ap-to-sta");
    puts(ok ? "PASS hwsim" : "FAIL hwsim");
    return !ok;
}
