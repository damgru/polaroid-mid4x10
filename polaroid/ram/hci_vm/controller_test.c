#include <assert.h>
#include <stdio.h>
#include "controller.h"
#include "ble176.h"

static void test_ble176(void)
{
    const uint8_t *p = ble176_report;
    assert(p[0] == 4 && p[1] == 0x3e && p[2] == sizeof ble176_report - 3);
    assert(p[3] == 2 && p[4] == 1 && p[5] == 3 && p[6] == 1);
    assert(!memcmp(p + 7, "\x76\x01\0\0\0\xc2", 6));
    assert(p[13] == sizeof ble176_report - 15);
    assert(p[14] == 2 && p[15] == 1 && p[16] == 6);
    assert(p[17] == 10 && p[18] == 9 && !memcmp(p + 19, "MIDBLE176", 9));
    assert(p[28] == 9 && p[29] == 255 && p[30] == 255 && p[31] == 255);
    assert(!memcmp(p + 32, "MID176", 6) && (int8_t)p[38] == -48);

    struct ble176 scan = {0};
    assert(ble176_wait(&scan, 10) == -1);
    ble176_command(&scan, 0x200b, 1, 25);
    assert(!scan.due_ms); // parameters alone do not enable scanning
    ble176_command(&scan, 0x200c, 1, 50);
    assert(ble176_wait(&scan, 50) == 1000 && ble176_wait(&scan, 1049) == 1);
    ble176_command(&scan, 0x200c, 0, 1050);
    assert(ble176_wait(&scan, 1050) == -1);
    ble176_command(&scan, 0x200c, 1, 1100);
    ble176_command(&scan, 0x200c, 1, 1200);
    assert(ble176_wait(&scan, 2100) == 100);
    ble176_command(&scan, 0x0c03, 0, 2200);
    assert(!scan.due_ms);
    ble176_command(&scan, 0x200c, 1, 3000);
    assert(ble176_wait(&scan, 4000) == 0 && ble176_wait(&scan, 4001) == 0);
}

int main(void)
{
    test_ble176();
    struct controller state = {0};
    uint8_t cmd[260] = {1}, reply[258];
    for (size_t i = 0; i < sizeof commands / sizeof *commands; ++i) {
        const struct command *spec = commands + i;
        cmd[1] = spec->opcode;
        cmd[2] = spec->opcode >> 8;
        cmd[3] = spec->input == 255 ? 1 : spec->input;
        size_t n = 4u + cmd[3];
        assert(!respond(&state, cmd, n - 1, reply));
        assert(respond(&state, cmd, n, reply) == 7u + spec->output);
        assert(reply[0] == 4 && reply[1] == 14 && reply[2] == 4 + spec->output && reply[3] == 1);
        assert(reply[4] == cmd[1] && reply[5] == cmd[2] && reply[6] == 0);
    }
    uint8_t page[] = {1, 4, 16, 1, 0}, ssp[] = {1, 0x56, 12, 1, 1};
    assert(respond(&state, page, 5, reply) == 17 && (reply[13] & 64) && (reply[15] & 8));
    assert(respond(&state, ssp, 5, reply) == 7 && state.ssp);
    page[4] = 1;
    assert(respond(&state, page, 5, reply) == 17 && (reply[9] & 1));
    page[4] = 2;
    assert(respond(&state, page, 5, reply) == 7 && reply[6] == 0x12);
    uint8_t reset[] = {1, 3, 12, 0}, vendor[] = {1, 0x53, 0xfd, 0};
    assert(respond(&state, reset, 4, reply) == 7 && !state.ssp);
    assert(respond(&state, vendor, 4, reply) == 7 && reply[6] == 1);
    // After H5 ACL echo, Android sends SET_EVENT_MASK and expects Command Complete.
    uint8_t mask[12] = {1, 1, 12, 8};
    const uint8_t complete[] = {4, 14, 4, 1, 1, 12, 0};
    assert(respond(&state, mask, sizeof mask, reply) == sizeof complete);
    assert(!memcmp(reply, complete, sizeof complete));
    mask[3] = 7;
    assert(respond(&state, mask, sizeof mask - 1, reply) == 7 && reply[6] == 0x12);
    assert(respond(&state, reset, sizeof reset, reply) == 7 && reply[6] == 0);
    puts("PASS VHCI command lengths, LE and SSP features, reset and unsupported commands");
}
