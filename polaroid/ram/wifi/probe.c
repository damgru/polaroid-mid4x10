// Diskless QEMU only. Two simulated radios, no physical uplink.
#include <arpa/inet.h>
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
    int fd = socket(AF_PACKET, SOCK_DGRAM, htons(0x88b5));
    strcpy(req.ifr_name, name);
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
    if (!start("wlan0", "/ap.conf"))
        return 1;
    sleep(2);
    if (!start("wlan1", "/sta.conf"))
        return 1;
    sleep(1);
    struct sockaddr_ll a = {0}, b = {0};
    int ap = radio("wlan0", &a), sta = radio("wlan1", &b), ok = 0;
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
    puts(ok ? "PASS hwsim" : "FAIL hwsim");
    return !ok;
}
