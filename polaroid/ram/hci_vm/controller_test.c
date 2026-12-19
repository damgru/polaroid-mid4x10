#include <assert.h>
#include <stdio.h>
#include "controller.h"

int main(void)
{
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
    puts("PASS VHCI command lengths, LE and SSP features, reset and unsupported commands");
}
