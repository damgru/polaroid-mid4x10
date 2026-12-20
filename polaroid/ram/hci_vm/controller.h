#pragma once
#ifdef __KERNEL__
#include <linux/random.h>
#include <linux/string.h>
#else
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/random.h>
#endif

// VM only. One dual-mode HCI 4.0 controller without remote devices.
// Command metadata follows Android's system/pdl/hci/hci_packets.pdl.
// Decimal command indices encode octet*10 + bit, as in ControllerImpl.
struct command {
    uint16_t opcode, index;
    uint8_t input, output;
};
static const struct command commands[] = {
    {0x080f,54,2,0}, {0x0c01,56,8,0}, {0x0c03,57,0,0}, {0x0c05,60,255,0},
    {0x0c12,67,7,2}, {0x0c13,70,248,0}, {0x0c14,71,0,248}, {0x0c16,73,2,0},
    {0x0c18,75,2,0}, {0x0c19,76,0,1}, {0x0c1a,77,1,0}, {0x0c1b,80,0,4},
    {0x0c1c,81,4,0}, {0x0c1d,82,0,4}, {0x0c1e,83,4,0}, {0x0c20,85,1,0},
    {0x0c23,90,0,3}, {0x0c24,91,3,0}, {0x0c25,92,0,2}, {0x0c26,93,2,0},
    {0x0c2f,104,1,0}, {0x0c31,105,1,0}, {0x0c33,106,7,0},
    {0x0c38,112,0,1}, {0x0c39,113,0,4}, {0x0c3a,114,255,0},
    {0x0c42,124,0,1}, {0x0c43,125,1,0}, {0x0c44,126,0,1}, {0x0c45,127,1,0},
    {0x0c46,130,0,1}, {0x0c47,131,1,0}, {0x0c52,171,241,0}, {0x0c55,175,0,1},
    {0x0c56,176,1,0}, {0x0c63,222,8,0}, {0x0c6c,245,0,2}, {0x0c6d,246,2,0},
    {0x1001,143,0,8}, {0x1002,0,0,64}, {0x1003,145,0,8}, {0x1004,146,1,10},
    {0x1005,147,0,7}, {0x1009,151,0,6}, {0x2001,250,8,0}, {0x2002,251,0,3},
    {0x2003,252,0,8}, {0x2005,254,6,0}, {0x2006,255,15,0}, {0x2007,256,0,1},
    {0x2008,257,32,0}, {0x2009,260,32,0}, {0x200a,261,1,0}, {0x200b,262,7,0},
    {0x200c,263,2,0}, {0x200f,266,0,1}, {0x2010,267,0,0}, {0x2018,277,0,8},
    {0x201c,283,0,8},
};

struct controller {
    uint8_t name[248], device_class[3], scan, le_host[2], ssp, le_scan, advertising;
    uint8_t page_activity[4], inquiry_activity[4], voice[2], inquiry_mode;
};

static size_t respond(struct controller *s, const uint8_t *cmd, size_t n, uint8_t reply[258])
{
    if (n < 4 || cmd[0] != 1 || n != 4u + cmd[3])
        return 0;
    uint16_t opcode = cmd[1] | (cmd[2] << 8);
    const uint8_t *arg = cmd + 4;
    memset(reply, 0, 258);
    reply[0] = 4;
    reply[1] = 0x0e;
    reply[2] = 4;
    reply[3] = 1;
    reply[4] = cmd[1];
    reply[5] = cmd[2];
    uint8_t *data = reply + 7;
    const struct command *spec = NULL;
    for (size_t i = 0; i < sizeof commands / sizeof *commands; ++i)
        if (commands[i].opcode == opcode)
            spec = &commands[i];
    if (!spec) {
        reply[6] = 1; // Unknown HCI Command, including optional vendor capabilities
        return 7;
    }
    if ((spec->input != 255 && spec->input != cmd[3]) ||
        (opcode == 0x0c05 && !cmd[3]) ||
        (opcode == 0x0c3a && (!cmd[3] || cmd[3] != 1 + arg[0] * 3)) ||
        (opcode == 0x1004 && arg[0] > 1)) {
        reply[6] = 0x12;
        return 7;
    }
    // Page 0: LE (38), SSP (51), extended features (63).
    static const uint8_t features[] = {0,0,0,0,0x40,0,0x08,0x80};
    reply[2] += spec->output;
    switch (opcode) {
    case 0x0c03:
        memset(s, 0, sizeof *s);
        memcpy(s->name, "QEMU VHCI", 9);
        memcpy(s->page_activity, "\0\x08\x12\0", 4);
        memcpy(s->inquiry_activity, s->page_activity, 4);
        break;
    case 0x0c13: memcpy(s->name, arg, 248); break;
    case 0x0c14: memcpy(data, s->name, 248); break;
    case 0x0c19: data[0] = s->scan; break;
    case 0x0c1a: s->scan = arg[0]; break;
    case 0x0c1b: memcpy(data, s->page_activity, 4); break;
    case 0x0c1c: memcpy(s->page_activity, arg, 4); break;
    case 0x0c1d: memcpy(data, s->inquiry_activity, 4); break;
    case 0x0c1e: memcpy(s->inquiry_activity, arg, 4); break;
    case 0x0c23: memcpy(data, s->device_class, 3); break;
    case 0x0c24: memcpy(s->device_class, arg, 3); break;
    case 0x0c25: memcpy(data, s->voice, 2); break;
    case 0x0c26: memcpy(s->voice, arg, 2); break;
    case 0x0c38: data[0] = 1; break;
    case 0x0c39: memcpy(data, "\x01\x33\x8b\x9e", 4); break;
    case 0x0c44: data[0] = s->inquiry_mode; break;
    case 0x0c45: s->inquiry_mode = arg[0]; break;
    case 0x0c55: data[0] = s->ssp; break;
    case 0x0c56: s->ssp = arg[0]; break;
    case 0x0c6c: memcpy(data, s->le_host, 2); break;
    case 0x0c6d: memcpy(s->le_host, arg, 2); break;
    case 0x1001: data[0] = data[3] = 6; data[4] = data[5] = 0xff; break;
    case 0x1002:
        for (size_t i=0; i < sizeof commands / sizeof *commands; ++i) {
            unsigned bit = commands[i].index;
            if (bit) data[bit/10] |= 1u << (bit%10);
        }
        break;
    case 0x1003: memcpy(data, features, 8); break;
    case 0x1004:
        data[0] = arg[0];
        data[1] = 1;
        if (!arg[0]) memcpy(data+2, features, 8);
        else data[2] = s->ssp | (s->le_host[0] << 1);
        break;
    case 0x1005: data[0] = 0xfd; data[1] = 3; data[3] = 8; break;
    case 0x1009: data[0] = 1; data[5] = 2; break; // synthetic address
    case 0x2002: data[0] = 27; data[2] = 8; break;
    case 0x200a: s->advertising = arg[0]; break;
    case 0x200c: s->le_scan = arg[0]; break;
    case 0x200f: data[0] = 8; break;
    case 0x2018:
#ifdef __KERNEL__
        get_random_bytes(data, 8);
#else
        if (getrandom(data, 8, 0) != 8) return 0;
#endif
        break;
    case 0x201c: data[0] = 0x3f; break;
    }
    return 3u + reply[2];
}
