// Disposable, network-isolated ARM QEMU only. A single hwsim client gets one test lease.
// No address or route is installed on the Android AP side, no uplink, no DNS.
#include <arpa/inet.h>
#include <errno.h>
#include <linux/if_ether.h>
#include <linux/if_packet.h>
#include <net/if.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>

static const uint8_t station[] = {2, 0, 0, 0, 0, 0}, accesspoint[] = {2, 0, 0, 0, 1, 0};
static const uint8_t gateway[] = {192, 0, 2, 1}, lease[] = {192, 0, 2, 2};
static const uint8_t cookie[] = {99, 130, 83, 99};

static unsigned be(const uint8_t *p) { return 256 * p[0] + p[1]; }
static void put(uint8_t *p, unsigned value) {
    p[0] = value >> 8;
    p[1] = value;
}
static unsigned checksum(const uint8_t *ip) {
    unsigned sum = 0;
    for (int i = 0; i < 20; i += 2)
        sum += be(ip + i);
    while (sum >> 16)
        sum = (sum & 65535) + (sum >> 16);
    return ~sum & 65535;
}

static int request_type(const uint8_t *ip, int n) {
    if (n < 28 + 244 || ip[0] != 0x45 || be(ip + 2) > (unsigned)n || (be(ip + 6) & 0x3fff) || ip[9] != 17 ||
        be(ip + 20) != 68 || be(ip + 22) != 67 || be(ip + 24) + 20 != be(ip + 2) ||
        be(ip + 2) < 28 + 244)
        return 0;
    int end = be(ip + 2) - 28;
    const uint8_t *p = ip + 28;
    if (p[0] != 1 || p[1] != 1 || p[2] != 6 || p[3] != 0 || memcmp(p + 28, station, 6) ||
        memcmp(p + 236, cookie, 4))
        return 0;
    int t = 0, server = 0, requested = 0;
    for (int i = 240; i < end;) {
        int c = p[i++];
        if (!c) continue;
        if (c == 255) {
            if (t == 1) return t;
            if (t != 3 || !requested) return 0;
            if (server) return t;
            // INIT-REBOOT has no server identifier. Accept only a direct
            // broadcast from 0.0.0.0 with zero ciaddr and giaddr.
            static const uint8_t zero[4] = {0}, broadcast[] = {255, 255, 255, 255};
            if (memcmp(ip + 12, zero, 4) || memcmp(ip + 16, broadcast, 4) ||
                memcmp(p + 12, zero, 4) || memcmp(p + 24, zero, 4))
                return 0;
            return t;
        }
        if (i == end) return 0;
        int len = p[i++];
        if (i + len > end) return 0;
        if (c == 53) {
            if (len != 1 || t) return 0;
            t = p[i];
        }
        if (c == 54 && (server++ || len != 4 || memcmp(p + i, gateway, 4))) return 0;
        if (c == 50 && (requested++ || len != 4 || memcmp(p + i, lease, 4))) return 0;
        i += len;
    }
    return 0;
}

static int dhcp(const uint8_t *in, int length, uint8_t *out) {
    int t = request_type(in, length);
    if (!t) return 0;
    // IPv4 with optional UDP checksum disabled, BOOTREPLY and fixed options.
    memset(out, 0, 328);
    out[0] = 0x45;
    out[8] = 64;
    out[9] = 17;
    put(out + 2, 328);
    memcpy(out + 12, gateway, 4);
    memset(out + 16, 255, 4);
    put(out + 10, checksum(out));
    put(out + 20, 67);
    put(out + 22, 68);
    put(out + 24, 308);
    uint8_t *p = out + 28;
    p[0] = 2;
    p[1] = 1;
    p[2] = 6;
    p[10] = 0x80;
    memcpy(p + 4, in + 32, 4);
    memcpy(p + 16, lease, 4);
    memcpy(p + 20, gateway, 4);
    memcpy(p + 28, station, 6);
    memcpy(p + 236, cookie, 4);
    const uint8_t options[] = {
        53, 1, t == 1 ? 2 : 5,  // OFFER or ACK
        54, 4, 192, 0, 2, 1,   // server identifier
        51, 4, 0, 0, 14, 16,   // lease duration in seconds
        1, 4, 255, 255, 255, 0,
        3, 4, 192, 0, 2, 1,
        6, 4, 192, 0, 2, 1,    // test address only, no DNS service
        255
    };
    memcpy(p + 240, options, sizeof(options));
    return 328;
}

static int from_station(const struct sockaddr_ll *src, int ifindex) {
    return src->sll_ifindex == ifindex && src->sll_halen == 6 &&
           src->sll_pkttype != PACKET_OUTGOING && !memcmp(src->sll_addr, station, 6);
}

// Only the ARM ping -s 12 -p 4d494434 probe (8-byte timeval and "MID4").
// Both the fixed IPv4 header and the ICMP message are exactly 20 bytes.
static int echo_reply(const uint8_t *in, int length, uint8_t *out, int leased, int packet_type) {
    if (!leased || packet_type != PACKET_HOST) return 0;
    if (length < 40 || in[0] != 0x45 || be(in + 2) != 40 || (be(in + 6) & ~0x4000u) ||
        !in[8] || in[9] != 1 || memcmp(in + 12, lease, 4) || memcmp(in + 16, gateway, 4) ||
        be(in + 20) != 0x0800 || be(in + 26) != 1 || memcmp(in + 36, "MID4", 4) ||
        checksum(in) || checksum(in + 20))
        return 0;
    memset(out, 0, 40);
    out[0] = 0x45;
    put(out + 2, 40);
    out[8] = 64;
    out[9] = 1;
    memcpy(out + 12, gateway, 4);
    memcpy(out + 16, lease, 4);
    put(out + 10, checksum(out));
    memcpy(out + 24, in + 24, 16);
    put(out + 22, checksum(out + 20));
    return 40;
}

static int arp_reply(const uint8_t *in, int length, uint8_t *out) {
    const uint8_t req[] = {0, 1, 8, 0, 6, 4, 0, 1};
    if (length < 28 || memcmp(in, req, 8) || memcmp(in + 8, station, 6) ||
        memcmp(in + 14, lease, 4) || memcmp(in + 24, gateway, 4))
        return 0;
    memcpy(out, req, 8);
    out[7] = 2;
    memcpy(out + 8, accesspoint, 6);
    memcpy(out + 14, gateway, 4);
    memcpy(out + 18, station, 6);
    memcpy(out + 24, lease, 4);
    return 28;
}

int main(void) {
    int fd = socket(AF_PACKET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    struct ifreq r = {.ifr_name = "wlan1"};
    if (fd < 0 || ioctl(fd, SIOCGIFHWADDR, &r) || memcmp(r.ifr_hwaddr.sa_data, accesspoint, 6) ||
        ioctl(fd, SIOCGIFINDEX, &r))
        return 1;
    struct sockaddr_ll addr = {.sll_family = AF_PACKET,
                               .sll_protocol = htons(ETH_P_ALL),
                               .sll_ifindex = r.ifr_ifindex,
                               .sll_halen = 6};
    if (bind(fd, (void *)&addr, sizeof(addr))) return 2;
    setbuf(stdout, NULL);
    int leased = 0;
    unsigned downs = 0;
    for (;;) {
        uint8_t in[2048], out[328];
        struct sockaddr_ll src = {0};
        socklen_t slen = sizeof(src);
        int n = recvfrom(fd, in, sizeof(in), 0, (void *)&src, &slen);
        if (n < 0) {
            // init starts us before wlan1 is up. AF_PACKET queues ENETDOWN
            // on bind and hooks this same socket again on NETDEV_UP.
            if (errno == EINTR) continue;
            if (errno != ENETDOWN || ++downs > 8) return 3;
            leased = 0;
            puts("VM ENETDOWN");
            continue;
        }
        downs = 0;
        if (!from_station(&src, addr.sll_ifindex)) continue;
        addr.sll_protocol = src.sll_protocol;
        int length;
        if (ntohs(src.sll_protocol) == ETH_P_IP) {
            if (n >= 20 && in[9] == 1) {
                length = echo_reply(in, n, out, leased, src.sll_pkttype);
                memcpy(addr.sll_addr, station, 6);
            } else {
                length = dhcp(in, n, out);
                memset(addr.sll_addr, 255, 6);
            }
        } else if (ntohs(src.sll_protocol) == ETH_P_ARP) {
            length = arp_reply(in, n, out);
            memcpy(addr.sll_addr, station, 6);
        } else
            continue;
        if (!length) continue;
        if (sendto(fd, out, length, 0, (void *)&addr, sizeof(addr)) != length) return 4;
        if (length == 328) leased = out[270] == 5;
        puts(length == 28 ? "VM ARP reply" : length == 40 ? "VM echo reply" :
             leased ? "VM ACK" : "VM OFFER");
    }
}
