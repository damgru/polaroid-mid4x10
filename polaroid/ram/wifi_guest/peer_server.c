// Diskless ARM guest helper. One guest hosts two radios, the other only a station.
#include <arpa/inet.h>
#include <fcntl.h>
#include <grp.h>
#include <net/if.h>
#include <netlink/genl/ctrl.h>
#include <netlink/genl/genl.h>
#include <netlink/netlink.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <unistd.h>
#include "peer_http.h"

#define BIT(n) (1U << (n))
typedef uint8_t u8;
typedef int8_t s8;
typedef uint16_t u16;
#include "mac80211_hwsim.h"

static const unsigned char peer[] = {2, 0x15, 0xb2, 0, 0, 0};

static void check(int ok)
{
    if (!ok) {
        puts("PEER134 FAIL");
        exit(1);
    }
}

static void module(const char *path, const char *args)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    check(fd >= 0 && !syscall(__NR_finit_module, fd, args, 0));
    close(fd);
}

// Allocate the peer with a distinct permanent MAC across the two kernels.
static void create_radio(void)
{
    struct nl_sock *s = nl_socket_alloc();
    check(s && !genl_connect(s));
    int id = genl_ctrl_resolve(s, "MAC80211_HWSIM");
    struct nl_msg *msg = nlmsg_alloc();
    check(id > 0 && msg && genlmsg_put(msg, 0, 0, id, 0, 0, HWSIM_CMD_NEW_RADIO, 1));
    check(!nla_put(msg, HWSIM_ATTR_PERM_ADDR, sizeof(peer), peer));
    check(nl_send_auto_complete(s, msg) >= 0 && !nl_wait_for_ack(s));
    puts("Radio ACK 0");
    nlmsg_free(msg);
    nl_socket_free(s);
    int fd = socket(AF_INET6, SOCK_DGRAM, 0);
    struct ifreq r = {.ifr_name = "wlan0"};
    check(!if_nametoindex("wlan1") && !ioctl(fd, SIOCGIFHWADDR, &r) &&
          !memcmp(r.ifr_hwaddr.sa_data, peer, sizeof(peer)));
    close(fd);
}

static void start(const char *dev, const char *config, int output)
{
    pid_t pid = fork();
    check(pid >= 0);
    if (!pid) {
        if (output >= 0 && dup2(output, STDOUT_FILENO) < 0) _exit(89);
        execl("/system/bin/wpa", "wpa", "-Dnl80211", "-i", dev, "-c", config, NULL);
        _exit(90);
    }
}

static void serve(void)
{
    unsigned index = if_nametoindex("wlan0");
    struct sockaddr_in6 local = {.sin6_family = AF_INET6, .sin6_scope_id = index,
                                 .sin6_port = htons(18080)};
    check(index && inet_pton(AF_INET6, "fe80::15:b2ff:fe00:0", &local.sin6_addr) == 1);
    int fd = socket(AF_INET6, SOCK_STREAM | SOCK_CLOEXEC, 0), one = 1;
    check(fd >= 0 && !setsockopt(fd, IPPROTO_IPV6, IPV6_V6ONLY, &one, sizeof(one)));
    check(!setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, "wlan0", sizeof("wlan0")));
    for (int i = 0; bind(fd, (void *)&local, sizeof(local)); i++) {
        check(i < 120);
        sleep(1);
    }
    check(!listen(fd, 1));
    puts("PEER134 listening");
    for (size_t i = 0; i < EXCHANGE_COUNT; ++i) {
        const struct exchange *tx = &exchanges[i];
        size_t length = strlen(tx->request);
        struct sockaddr_in6 from = {0};
        socklen_t len = sizeof(from);
        int conn = accept(fd, (void *)&from, &len);
        check(conn >= 0 && len == sizeof(from) && from.sin6_scope_id == index &&
              IN6_IS_ADDR_LINKLOCAL(&from.sin6_addr) &&
              !IN6_ARE_ADDR_EQUAL(&from.sin6_addr, &local.sin6_addr));
        struct timeval timeout = {.tv_sec = 10};
        check(!setsockopt(conn, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)));
        check(!setsockopt(conn, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout)));
        char data[256];
        check(length < sizeof(data));
        size_t used = 0;
        while (used < length) {
            ssize_t n = recv(conn, data + used, sizeof(data) - used, 0);
            check(n > 0);
            used += (size_t)n;
            check(used <= length && !memcmp(data, tx->request, used));
        }
        for (size_t sent = 0; sent < tx->size;) {
            ssize_t n = send(conn, tx->response + sent, tx->size - sent, MSG_NOSIGNAL);
            check(n > 0);
            sent += (size_t)n;
        }
        check(!shutdown(conn, SHUT_WR));
        close(conn);
    }
    puts("PEER134 exact request and reply");
    sleep(3);
    close(fd);
}

#ifdef MID_MEDIA
#include <peer_clip.h>
int serve_media(void);

// Only the diskless test station runs this client. Android uses WebView.
static void fetch_media(void)
{
    static const char request[] = "GET /fixture.webm HTTP/1.1\r\nHost: 192.0.2.3:18081\r\n"
                                  "Range: bytes=0-\r\nConnection: close\r\n\r\n";
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    check(fd >= 0);
    struct timeval limit = {.tv_sec = 10};
    check(!setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof(limit)));
    check(!setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof(limit)));
    check(!setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, "wlan0", sizeof("wlan0")));
    struct ifreq r = {.ifr_name = "wlan0"};
    struct sockaddr_in local = {.sin_family = AF_INET};
    check(inet_pton(AF_INET, "192.0.2.2", &local.sin_addr) == 1);
    memcpy(&r.ifr_addr, &local, sizeof(local));
    check(!ioctl(fd, SIOCSIFADDR, &r));
    struct sockaddr_in remote = {.sin_family = AF_INET, .sin_port = htons(18081)};
    check(inet_pton(AF_INET, "192.0.2.3", &remote.sin_addr) == 1);
    sleep(6);
    check(!connect(fd, (void *)&remote, sizeof(remote)));
    check(send(fd, request, sizeof(request) - 1, MSG_NOSIGNAL) == sizeof(request) - 1);
    static char reply[sizeof(clip) + 1024];
    size_t used = 0;
    for (;;) {
        check(used < sizeof(reply));
        ssize_t n = recv(fd, reply + used, sizeof(reply) - used, 0);
        check(n >= 0);
        if (!n) break;
        used += n;
    }
    close(fd);
    char *end = strstr(reply, "\r\n\r\n");
    check(end && !strncmp(reply, "HTTP/1.1 206 ", 13) &&
          (size_t)(end + 4 - reply) + sizeof(clip) == used && !memcmp(end + 4, clip, sizeof(clip)));
    puts("PEER134 media received");
}
#endif

int main(void)
{
    setbuf(stdout, NULL);
    char model[32];
    int fd = open("/sys/firmware/devicetree/base/model", O_RDONLY | O_CLOEXEC);
    check(getppid() == 1 && getuid() == 0 && !access("/midlab-only", F_OK) &&
          read(fd, model, sizeof(model)) == sizeof("linux,dummy-virt") &&
          !memcmp(model, "linux,dummy-virt", sizeof("linux,dummy-virt")));
    close(fd);
    check(!if_nametoindex("wlan0") && !if_nametoindex("wlan1"));
    int ispeer = !access("/peer", F_OK);
    module("/libarc4.ko", "");
    if (!access("/ccm.ko", F_OK)) module("/ccm.ko", "");
    module("/mac80211.ko", "");
    module("/mac80211_hwsim.ko", ispeer ? "radios=0" : "radios=2");
    if (ispeer) {
        create_radio();
        start("wlan0", "/sta.conf", -1);
        serve();
#ifdef MID_MEDIA
        check(!serve_media());
#endif
    } else {
        int events[2];
        check(!pipe2(events, O_CLOEXEC));
        start("wlan1", "/ap.conf", events[1]);
        close(events[1]);
        sleep(1);
        start("wlan0", "/sta.conf", -1);
        // Observe both actual associations before waiting for IPv6 duplicate address detection.
        FILE *ap = fdopen(events[0], "r");
        check(ap != NULL);
        char line[256];
        int local = 0, remote = 0;
        while (!local || !remote) {
            check(fgets(line, sizeof(line), ap) != NULL);
            fputs(line, stdout);
            local |= !strcmp(line, "wlan1: AP-STA-CONNECTED 02:00:00:00:00:00\n");
            remote |= !strcmp(line, "wlan1: AP-STA-CONNECTED 02:15:b2:00:00:00\n");
        }
        sleep(5);
        pid_t child = fork();
        check(child >= 0);
        if (!child) {
            if (setgroups(0, NULL) || setgid(2000) || setuid(2000)) _exit(91);
            execl("/system/bin/mid4x10-vm-http6", "client", NULL);
            _exit(92);
        }
        int status;
        check(waitpid(child, &status, 0) == child && WIFEXITED(status) && !WEXITSTATUS(status));
#ifdef MID_MEDIA
        fetch_media();
#endif
    }
    puts("PEER134 PASS 0");
    return 0;
}
