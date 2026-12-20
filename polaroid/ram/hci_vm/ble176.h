#pragma once
#include <stdint.h>

// H4 Event, LE Meta, one legacy ADV_NONCONN_IND from a fictitious static random
// address in little-endian order. AD structures contain no physical radio data.
static const uint8_t ble176_report[] = {
    0x04, 0x3e, 36, 0x02, 1, 0x03, 0x01,
    0x76, 0x01, 0, 0, 0, 0xc2, 24,
    2, 0x01, 0x06,
    10, 0x09, 'M', 'I', 'D', 'B', 'L', 'E', '1', '7', '6',
    9, 0xff, 0xff, 0xff, 'M', 'I', 'D', '1', '7', '6',
    0xd0, // signed RSSI -48 dBm
};
_Static_assert(sizeof ble176_report == 39, "HCI report length");

// Keep a single pending report. A successful re-enable restarts the delay.
// Reset or disable cancels the pending event before any further write.
struct ble176 {
    int64_t due_ms;
};

static void ble176_command(struct ble176 *scan, uint16_t opcode, uint8_t enabled, int64_t now)
{
    if (opcode == 0x0c03)
        scan->due_ms = 0;
    else if (opcode == 0x200c)
        scan->due_ms = enabled == 1 ? now + 1000 : 0;
}

static int ble176_wait(const struct ble176 *scan, int64_t now)
{
    if (!scan->due_ms) return -1;
    return now >= scan->due_ms ? 0 : (int)(scan->due_ms - now);
}
