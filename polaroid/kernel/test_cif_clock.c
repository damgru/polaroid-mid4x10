// SPDX-License-Identifier: GPL-2.0-or-later
// Host-only. test_camera.py supplies the Linux branch tables and clock functions.
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int spinlock_t;
struct clk_hw { unsigned int parents; };
#define __initconst
#define __iomem
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
#define BIT(n) (1U << (n))
#define min_t(t, a, b) ((t)(a) < (t)(b) ? (t)(a) : (t)(b))
#define DIV_ROUND_UP_ULL(a, b) (((a) + (b) - 1) / (b))
#define is_power_of_2(x) ((x) && !((x) & ((x) - 1)))
#define __ffs(x) __builtin_ctz(x)
#define container_of(p, t, member) ((t *)((char *)(p) - offsetof(t, member)))
#define clk_hw_get_num_parents(p) ((p)->parents)
#define spin_lock_irqsave(l, f) ((void)(f))
#define spin_unlock_irqrestore(l, f) ((void)(f))
#define __acquire(l) ((void)0)
#define __release(l) ((void)0)
#define readl(p) (*(u32 *)(p))
#define ioread32be(p) __builtin_bswap32(readl(p))
#define iowrite32be(v, p) writel(__builtin_bswap32(v), p)

static u32 cru[0x100 / 4], last;

static void writel(u32 value, void *reg)
{
    u32 mask = value >> 16;
    last = value;
    readl(reg) = (readl(reg) & ~mask) | (value & mask);
}

#define pr_err(...) ((void)0)
#include "clock.inc"

static void *address(int offset)
{
    assert(offset >= 0 && offset % 4 == 0 && (size_t)offset < sizeof(cru));
    return &cru[offset / 4];
}

static struct clk_mux mux(struct rockchip_clk_branch b)
{
    assert(b.mux_width && b.mux_width <= 2 && b.mux_shift + b.mux_width <= 16);
    return (struct clk_mux){
        .hw.parents = b.num_parents, .reg = address(b.muxdiv_offset),
        .mask = BIT(b.mux_width) - 1, .shift = b.mux_shift, .flags = b.mux_flags
    };
}

int main(void)
{
    struct clk_mux out = mux(cif_mux), uart = mux(uart_mux);
    struct clk_divider div = {
        .reg = address(cif_div.muxdiv_offset), .shift = cif_div.div_shift,
        .width = cif_div.div_width, .flags = cif_div.div_flags
    };
    assert(!strcmp(uart1.parent_names[0], uart_mux.name));
    assert(!strcmp(cif_div.parent_names[0], cif_mux.name));
    assert(uart.reg == address(0x78) && uart.hw.parents == 4);
    assert(out.hw.parents == 2 && !strcmp(cif_mux.parent_names[1], "xin24m"));
    assert(!clk_mux_set_parent(&uart.hw, 2));
    assert(last == 0xc0008000U);
    assert(!clk_mux_set_parent(&out.hw, 1));
    if (clk_mux_get_parent(&uart.hw) != 2) {
        puts("CIF overwrote UART12");
        return 2;
    }
    assert(!strcmp(cif_mux.parent_names[0], cif_pll.name));
    assert(cif_div.id == SCLK_CIF_OUT && cif_mux.id == SCLK_CIF_OUT_SRC);
    assert(out.reg == address(0xb8) && div.reg == out.reg && last == 0x00800080U);
#if TEST_PIXEL
    struct clk_gate gate = {
        .reg = address(pixel_gate.gate_offset), .bit_idx = pixel_gate.gate_shift,
        .flags = pixel_gate.gate_flags
    };
    struct rockchip_inv_clock phase = {
        .reg = address(pixel_inv.muxdiv_offset), .shift = pixel_inv.div_shift,
        .flags = pixel_inv.div_flags
    };
    assert(pixel_inv.id == 371 && !strcmp(pixel_inv.parent_names[0], pixel_gate.name));
    assert(gate.reg == address(0xdc) && phase.reg == address(0xbc));
    // Preserve all neighbouring divider, mux and gate bits, including VIO.
    for (u32 bits = 0; bits <= 0xffff; bits++) {
        readl(gate.reg) = readl(phase.reg) = bits;
        assert(!clk_gate_enable(&gate.hw) && clk_gate_is_enabled(&gate.hw));
        assert(last == 0x00080000 && readl(gate.reg) == (bits & ~BIT(3)));
        assert(!rockchip_inv_set_phase(&phase.hw, 180));
        assert(last == 0x00800080 && readl(phase.reg) == (bits | BIT(7)));
        assert(rockchip_inv_get_phase(&phase.hw) == 180);
        assert(rockchip_inv_set_phase(&phase.hw, 90) == -EINVAL);
        assert(readl(phase.reg) == (bits | BIT(7)));
        assert(!rockchip_inv_set_phase(&phase.hw, 0));
        assert(last == 0x00800000 && readl(phase.reg) == (bits & ~BIT(7)));
        assert(!rockchip_inv_get_phase(&phase.hw));
        clk_gate_disable(&gate.hw);
        assert(!clk_gate_is_enabled(&gate.hw));
        assert(last == 0x00080008 && readl(gate.reg) == (bits | BIT(3)));
    }
#endif
    for (unsigned int parent = 0; parent < 4; parent++) {
        for (unsigned int source = 0; source < 2; source++) {
            for (unsigned int divisor = 1; divisor <= 32; divisor++) {
                readl(uart.reg) = 0x1234;
                readl(out.reg) = 0xab03;
                assert(!clk_mux_set_parent(&uart.hw, parent));
                assert(!clk_mux_set_parent(&out.hw, source));
                assert(last == (0x00800000U | (source << 7)));
                // A synthetic exact ratio exercises every encoding.
                assert(!clk_divider_set_rate(&div.hw, 24000000, 24000000UL * divisor));
                assert(last == (0x007c0000U | ((divisor - 1) << 2)));
                assert(clk_mux_get_parent(&out.hw) == source);
                assert(clk_mux_get_parent(&uart.hw) == parent);
                assert(readl(out.reg) == (0xab03 | (source << 7) | ((divisor - 1) << 2)));
                assert(readl(uart.reg) == (0x1234 | (parent << 14)));
            }
        }
    }
    puts("PASS CIF and UART12 isolated");
}
