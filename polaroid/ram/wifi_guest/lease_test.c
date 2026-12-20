// Feed packets to the parser in memory. Never call the network entry point.
#include <assert.h>
#define main guest_main
#include "lease.c"
#undef main

static void test_echo(void) {
    struct sockaddr_ll src = {.sll_ifindex = 4, .sll_halen = 6, .sll_pkttype = PACKET_HOST};
    memcpy(src.sll_addr, station, 6);
    assert(from_station(&src, 4));
    assert(!from_station(&src, 3));
    src.sll_pkttype = PACKET_OUTGOING;
    assert(!from_station(&src, 4));
    src.sll_pkttype = PACKET_HOST;
    src.sll_addr[5]++;
    assert(!from_station(&src, 4));
    uint8_t in[40] = {0x45}, out[40];
    put(in + 2, 40);
    in[6] = 0x40;
    in[8] = 64;
    in[9] = 1;
    memcpy(in + 12, lease, 4);
    memcpy(in + 16, gateway, 4);
    in[20] = 8;
    put(in + 24, 1234);
    put(in + 26, 1);
    memcpy(in + 28, "12345678MID4", 12);
    put(in + 10, checksum(in));
    put(in + 22, checksum(in + 20));
    assert(!echo_reply(in, sizeof(in), out, 0, PACKET_HOST));
    assert(!echo_reply(in, sizeof(in), out, 1, PACKET_BROADCAST));
    assert(echo_reply(in, sizeof(in), out, 1, PACKET_HOST) == 40);
    assert(out[0] == 0x45 && be(out + 2) == 40 && out[8] == 64 && out[9] == 1);
    assert(!memcmp(out + 12, gateway, 4) && !memcmp(out + 16, lease, 4));
    assert(!be(out + 20) && !memcmp(out + 24, in + 24, 16));
    assert(!checksum(out) && !checksum(out + 20));
    for (int n = 0; n < 40; ++n) assert(!echo_reply(in, n, out, 1, PACKET_HOST));
    int offsets[] = {0, 3, 6, 7, 9, 10, 15, 19, 20, 21, 22, 27, 36};
    for (size_t i = 0; i < sizeof(offsets) / sizeof(*offsets); ++i) {
        uint8_t bad[40];
        memcpy(bad, in, sizeof(in));
        int pos = offsets[i];
        bad[pos] ^= 1;
        if (pos != 10 && pos != 22) {
            put(bad + 10, 0);
            put(bad + 22, 0);
            put(bad + 10, checksum(bad));
            put(bad + 22, checksum(bad + 20));
        }
        assert(!echo_reply(bad, 40, out, 1, PACKET_HOST));
    }
}

int main(void) {
    test_echo();
    uint8_t in[328] = {0x45}, out[328];
    in[9] = 17;
    put(in + 2, sizeof(in));
    put(in + 20, 68);
    put(in + 22, 67);
    put(in + 24, sizeof(in) - 20);
    uint8_t *p = in + 28;
    p[0] = 1;
    p[1] = 1;
    p[2] = 6;
    put(p + 4, 1234);
    memcpy(p + 28, station, 6);
    memcpy(p + 236, cookie, 4);
    const uint8_t discover[] = {53, 1, 1, 255};
    const uint8_t request[] = {50, 4, 192, 0, 2, 2, 53, 1, 3, 54, 4, 192, 0, 2, 1, 255};
    memcpy(p + 240, discover, sizeof(discover));
    assert(dhcp(in, sizeof(in), out) == 328);
    assert(out[270] == 2 && checksum(out) == 0);
    assert(be(out + 32) == 1234 && !memcmp(out + 44, lease, 4));
    assert(be(out + 20) == 67 && be(out + 22) == 68);
    p[242] = 3;
    assert(!dhcp(in, sizeof(in), out));
    memcpy(p + 240, request, sizeof(request));
    assert(dhcp(in, sizeof(in), out) == 328 && out[270] == 5);
    assert(!memcmp(out + 273, gateway, 4) && be(out + 281) == 3600);
    for (int n = 0; n < 328; n++) assert(!dhcp(in, n, out));
    // Fragment, protocol, port, cookie, station, address, type, server, end marker.
    int offsets[] = {6, 9, 21, 23, 28 + 236, 28 + 28, 28 + 245, 28 + 248, 28 + 254, 28 + 255};
    for (size_t i = 0; i < sizeof(offsets) / sizeof(*offsets); i++) {
        in[offsets[i]] ^= 1;
        assert(!dhcp(in, sizeof(in), out));
        in[offsets[i]] ^= 1;
    }
    p[241] = 255;
    assert(!dhcp(in, sizeof(in), out));
    // A cached INIT-REBOOT broadcast requests the same address without option 54.
    const uint8_t reboot[] = {53, 1, 3, 50, 4, 192, 0, 2, 2, 255};
    memset(p + 240, 0, sizeof(in) - 28 - 240);
    memcpy(p + 240, reboot, sizeof(reboot));
    assert(!dhcp(in, sizeof(in), out));
    memset(in + 16, 255, 4);
    assert(dhcp(in, sizeof(in), out) == 328 && out[270] == 5);
    assert(be(out + 32) == 1234 && !memcmp(out + 44, lease, 4));
    assert(!memcmp(out + 273, gateway, 4) && be(out + 281) == 3600);
    int bad_reboot[] = {12, 16, 28 + 12, 28 + 24, 28 + 28, 28 + 243, 28 + 248, 28 + 249};
    for (size_t i = 0; i < sizeof(bad_reboot) / sizeof(*bad_reboot); i++) {
        in[bad_reboot[i]] ^= 1;
        assert(!dhcp(in, sizeof(in), out));
        in[bad_reboot[i]] ^= 1;
    }
    memcpy(p + 240, request, sizeof(request));
    p[254]++;
    assert(!dhcp(in, sizeof(in), out));
    uint8_t arp[28] = {0, 1, 8, 0, 6, 4, 0, 1};
    memcpy(arp + 8, station, 6);
    memcpy(arp + 14, lease, 4);
    memcpy(arp + 24, gateway, 4);
    assert(arp_reply(arp, sizeof(arp), out) == 28 && out[7] == 2);
    assert(!memcmp(out + 8, accesspoint, 6) && !memcmp(out + 18, station, 6));
    assert(!arp_reply(arp, 27, out));
    arp[27]++;
    assert(!arp_reply(arp, sizeof(arp), out));
    puts("PASS isolated DHCP, ARP and echo packet tests");
    return 0;
}
