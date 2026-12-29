"""Run the actual QEMU WIN0 observer on synthetic Rockchip v1 page tables."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class VopSampleTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("WIN0_LOG"), "private merged QEMU trace")
    def test_private_win0(self):
        log = Path(os.environ["WIN0_LOG"]).read_bytes()
        from sd_panel import check_android_panel
        check_android_panel(log, backlight=True)
        self.assertLess(log.index(b"init: ... started service 'bootanim' has pid "), log.index(b"MID4X10-WIN0"))
        self.assertLess(log.index(b"MID4X10-panel-end"), log.index(b"MID4X10-WIN0"))
        traces = [line for line in log.splitlines() if b"MID4X10-WIN0" in line]
        self.assertEqual(traces, [b"MID4X10-WIN0 1024x600 varied=1", b"MID4X10-WIN0 1024x600 varied=2"])

    def test_buffers(self):
        patch = Path(__file__).with_name("qemu-10.2.1-gic.patch").read_text()
        added = "\n".join(line[1:] for line in patch.splitlines() if line.startswith("+"))
        code = added[added.index("typedef struct MidVop"):added.index("static void mid4x10_vop_update")]
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "probe"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-x", "c",
                            "-", "-o", exe], input=HEADER + code + CASES, text=True, check=True)
            result = subprocess.run([exe], capture_output=True, check=True)
            self.assertEqual(result.stderr.splitlines(),
                             [b"MID4X10-WIN0 1024x600 varied=1", b"MID4X10-WIN0 1024x600 varied=2",
                              b"MID4X10-TILES phase=0 order=RGB",
                              b"MID4X10-TILES phase=1 order=BGR"])


HEADER = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define BIT(n) (1U << (n))
typedef int qemu_irq;
typedef struct Timer QEMUTimer;
static uint32_t extract32(uint32_t x, unsigned pos, unsigned len) {
    return (x >> pos) & (BIT(len) - 1);
}
static uint32_t ldl_le_p(const uint8_t *p) {
    return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24;
}
static void put(uint8_t *p, uint32_t x) {
    for (unsigned i = 0; i < 4; i++) p[i] = x >> (8 * i);
}
"""

CASES = r"""
static void tile_frame(uint8_t *ram, unsigned phase) {
    /* First layout in RGB and rotated layout with red and blue exchanged. */
    const uint32_t colors[2][4] = {
        {0xff0000, 0x00ff00, 0x0000ff, 0xffff00},
        {0x00ff00, 0xff0000, 0x00ffff, 0x0000ff}
    };
    for (unsigned y = 0; y < 600; y++)
        for (unsigned x = 0; x < 1024; x++)
            put(ram + (602 - y) * 4096 + x * 4, colors[phase][2 * (y / 300) + x / 512]);
}

int main(void) {
    static uint8_t ram[603 * 4096];
    static MidVop v;
    const uint32_t base = 0x40000000;
    v.ram = ram;
    v.base = base;
    v.size = sizeof(ram);
    v.mmu[0] = base;
    v.mmu[1] = 1;
    v.reg[0] = 1;
    v.reg[0x2c/4] = BIT(10);
    v.reg[0x20/4] = 0x7ff000; /* cross a directory boundary */
    v.reg[0x30/4] = 1024;
    v.reg[0x34/4] = v.reg[0x38/4] = (599 << 16) | 1023;
    put(ram + 4, base + 4097);
    put(ram + 8, base + 8193);
    for (unsigned i = 0; i < 600; i++)
        put(ram + 8188 + i * 4, base + (602 - i) * 4096 + 3);
    mid4x10_sample(&v);
    assert(v.observed == 0); /* uniform */
    ram[602 * 4096] = 1;
    for (unsigned i = 0; i < 7; i++) {
        const unsigned regs[] = {0, 0, 0x20, 0x2c, 0x30, 0x34, 0x38};
        const uint32_t masks[] = {BIT(30), BIT(3), 4, BIT(10), 1, 1, 1};
        v.reg[regs[i]/4] ^= masks[i];
        mid4x10_sample(&v);
        assert(v.observed == 0);
        v.reg[regs[i]/4] ^= masks[i];
    }
    uint8_t *last = ram + 8188 + 599 * 4;
    uint32_t valid = ldl_le_p(last);
    uint32_t invalid[] = {valid & ~1U, valid & ~2U, base - 4096 + 3,
                          base + sizeof(ram) + 3};
    for (unsigned i = 0; i < 4; i++) {
        put(last, invalid[i]);
        mid4x10_sample(&v);
        assert(v.observed == 0);
    }
    put(last, valid);
    put(ram + 8, base + 8192);
    mid4x10_sample(&v);
    assert(v.observed == 0);
    put(ram + 8, base + 8193);
    v.mmu[1] = 5;
    mid4x10_sample(&v);
    assert(v.observed == 0);
    v.mmu[1] = 1;
    mid4x10_sample(&v);
    assert(v.observed == 1);
    ram[3 * 4096 + 3] = 255; /* alpha only */
    mid4x10_sample(&v);
    assert(v.observed == 1);
    ram[3 * 4096 + 31 * 128] = 42;
    mid4x10_sample(&v);
    assert(v.observed == 2);
    tile_frame(ram, 0);
    mid4x10_sample(&v);
    assert(!v.video_seen);
    v.video_tiles = true;
    put(last, invalid[0]);
    mid4x10_sample(&v);
    assert(!v.video_seen);
    put(last, valid);
    uint8_t *point = ram + (602 - 125) * 4096 + 192 * 4;
    put(point, 0xee0000);
    mid4x10_sample(&v);
    assert(!v.video_seen);
    put(point, 0xef1010);
    mid4x10_sample(&v);
    mid4x10_sample(&v);
    assert(v.video_seen == 1);
    tile_frame(ram, 1);
    mid4x10_sample(&v);
    mid4x10_sample(&v);
    assert(v.video_seen == 3 && v.observed == 2);
    return 0;
}
"""
