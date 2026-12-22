"""Read the simulated RK3126 scanout mapping while a diskless guest is stopped."""
import struct

from check_stock import require
from qemu_handoff import request


def row_pixels(y, success=True):
    if y < 48:
        return b"".join(struct.pack("<I", c) * 256 for c in (0xff0000, 0xff00, 0xff, 0xffffff))
    row = [0x102030] * 1024
    if success:
        for x in range(320, 704):
            center = x if x < 448 else 896 - x
            if center - 32 <= y <= center + 32:
                row[x] = 0xff80
    else:
        for x in range(352, 672):
            if min(abs(y - (x - 192)), abs(y - (832 - x))) <= 32:
                row[x] = 0xff3040
    return struct.pack("<1024I", *row)


def verify_frame(read):
    def reg(addr):
        return struct.unpack("<I", read(addr, 4))[0]

    def page(addr):
        require(0x60000000 <= addr < 0x80000000 and not (addr & 4095)
                and not 0x68400000 <= addr < 0x69400000, "invalid panel RAM page")
        return addr

    vop = 0x1010e000
    mmu = vop + 0x300
    axi = reg(vop + 0x2c)
    require(reg(mmu + 4) & 5 == 1 and axi & (1 << 10), "VOP MMU inactive")
    require(reg(vop) & 0x40000039 == 1 and reg(vop + 0x30) & 0xffff == 1024 and
            reg(vop + 0x34) & 0x1fff1fff == (599 << 16 | 1023) and
            reg(vop + 0x38) & 0x0fff0fff == (599 << 16 | 1023), "unexpected WIN0 mode")
    # RK3126 shares RK3036 timing fields. Ignore reserved bits and live IRQ status.
    for offset, expected in ((0x6c, 1152 << 16 | 10), (0x70, 110 << 16 | 1134),
                             (0x74, 616 << 16 | 2), (0x78, 10 << 16 | 610)):
        require(reg(vop + offset) & 0x1fff1fff == expected, "unexpected VOP panel timing")
    require((reg(vop + 0x10) >> 12) & 0xfff == 610, "unexpected VOP line flag")
    # LVDS enabled with inverted pixel clock, no HDMI, parallel RGB or MIPI output.
    lvds = (1 << 26) | (1 << 27)
    other_outputs = (1 << 22) | (1 << 24) | (1 << 28)
    require(axi & (lvds | other_outputs) == lvds, "unexpected VOP output route")
    # DSP_CTRL0 selects P888, negative sync polarity and dithering to six bits.
    require(reg(vop + 4) & 0x08000cff == 0x08000c00 and not reg(vop + 8) & (1 << 24),
            "unexpected VOP polarity, dither or blanking")
    # GPIO0_D3 is the factory active-low lcd_en signal.
    require(reg(0x2007c004) & (1 << 27) and not reg(0x2007c000) & (1 << 27),
            "LCD enable must be an active-low output")
    require([reg(0x20050000 + off) for off in (4, 8, 12)] == [1856, 931, 11],
            "unexpected PWM0 clock or brightness")
    directory = page(reg(mmu))
    start = reg(vop + 0x20)
    require(start % 4096 == 0 and start + 600 * 4096 <= 1 << 32, "invalid WIN0 base")
    pages = set()
    for y in range(600):
        iova = start + y * 4096
        entry = reg(directory + (iova >> 22) * 4)
        require(entry & 1, "unmapped WIN0 directory")
        table = page(entry & ~4095)
        entry = reg(table + ((iova >> 12) & 1023) * 4)
        require(entry & 3 == 3, "unreadable WIN0 page")
        addr = page(entry & ~4095)
        require(addr not in pages, "aliased WIN0 rows")
        pages.add(addr)
        row = b"".join(read(addr + offset, 1024) for offset in range(0, 4096, 1024))
        require(row == row_pixels(y), f"unexpected WIN0 pixels at row {y}")


def check_scanout(sock, read):
    require(request(sock, "Qqemu.PhyMemMode:1") == b"OK", "cannot inspect physical VM memory")
    try:
        verify_frame(read)
    finally:
        require(request(sock, "Qqemu.PhyMemMode:0") == b"OK", "cannot restore virtual VM reads")
    print("PASS simulated LCD enable, LVDS timing, PWM0 and all 614400 mapped WIN0 pixels")
