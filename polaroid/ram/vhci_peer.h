#pragma once

// QEMU controller shared by the first-stage and Binder tests.
static bool respond(int fd) {
    uint8_t cmd[260];
    ssize_t n = read(fd, cmd, sizeof(cmd));
    if (n >= 5 && cmd[0] == 2) {
        // Loop an ACL frame back unchanged through the Linux user channel.
        CHECK(n == 5 + cmd[3] + (cmd[4] << 8));
        CHECK(write(fd, cmd, n) == n);
        return true;
    }
    CHECK(n >= 4 && cmd[0] == 1 && n == 4 + cmd[3]);
    uint8_t reply[258] = {4, 0x0e, 4, 1, cmd[1], cmd[2], 0};
    unsigned opcode = cmd[1] | cmd[2] << 8;
#ifdef VQ0_ROM
    static bool setup;
#endif
    switch (opcode) {
#ifdef VQ0_ROM
        case 0xfc61: // Read controller identification registers
            CHECK(cmd[3] == 5 && (cmd[5] == 0x38 || cmd[5] == 0xa4));
            if (cmd[5] == 0x38) {
                reply[7] = 0x23;
                reply[8] = 0x87;
                setup = true;
            }
            reply[2] += 2;
            break;
        case 0xfc6d:
            reply[7] = VQ0_ROM;
            reply[2]++;
            break;
        case 0xfc20:
            CHECK(cmd[3] && fragment(cmd));
            reply[7] = cmd[4];
            reply[2]++;
            break;
#endif
        case 0x1001:
            reply[7] = reply[10] = 1;
#ifdef VQ0_ROM
            if (setup) {
                reply[7] = reply[10] = 6;
                reply[8] = 0x0b;
                reply[11] = 0x5d;
                reply[13] = 0x23;
                reply[14] = 0x87;
                setup = false;
            }
#endif
            reply[2] += 8;
            break;
        case 0x1003: reply[2] += 8; break; // features
        case 0x1005: reply[7] = 64; reply[10] = 4; reply[2] += 7; break; // ACL buffers
        case 0x1009: reply[7] = 1; reply[12] = 2; reply[2] += 6; break; // synthetic address
        case 0x0c14: reply[2] += 248; break; // local name
        case 0x0c23: reply[2] += 3; break; // class
        case 0x0c25: reply[2] += 2; break; // voice
        case 0x0c38: reply[7] = 1; reply[2]++; break; // supported IAC count
        case 0x0c39: reply[7] = 1; reply[8] = 0x33; reply[9] = 0x8b; reply[10] = 0x9e; reply[2] += 4; break;
        case 0x0c03: case 0x0c05: case 0x0c16: case 0x0c18: case 0x0c1a: case 0x0c2f: break;
        default: dprintf(1, "Unexpected VHCI command %04x\n", opcode); return false;
    }
    CHECK(write(fd, reply, 3 + reply[2]) == 3 + reply[2]);
    return true;
}
