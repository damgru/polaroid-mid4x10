// Optional diskless PID 1 indicator. Only use the live fbdev interface.
// Never rely on a physical framebuffer address inherited from the loader.
#pragma once

// Linux ARM32 FBIOGET_FSCREENINFO and FBIOGET_VSCREENINFO layouts.
struct wait_fb_fix {
    char id[16];
    unsigned smem_start, smem_len, type, type_aux, visual;
    unsigned short xpanstep, ypanstep, ywrapstep;
    unsigned line_length, mmio_start, mmio_len, accel;
    unsigned short capabilities, reserved[2];
};

struct wait_fb_var {
    unsigned width, height, virtual_width, virtual_height, xoffset, yoffset;
    unsigned bpp, grayscale;
    struct { unsigned offset, length, msb_right; } rgb[3], alpha;
    unsigned nonstd, rest[19];
};

_Static_assert(sizeof(struct wait_fb_fix) == 68 && sizeof(struct wait_fb_var) == 160,
               "unexpected ARM32 fbdev ABI");

static int wait_panel_mode(long fd)
{
    struct wait_fb_fix fix;
    struct wait_fb_var var;
    if (syscall5(54, fd, 0x4602, (word)&fix, 0, 0) != 0 ||
        syscall5(54, fd, 0x4600, (word)&var, 0, 0) != 0)
        return 0;
    // Packed truecolor XRGB8888, with the entire visible area at offset 0.
    if (fix.type || fix.visual != 2 || fix.line_length != 4096 || fix.smem_len < 600 * 4096 ||
        var.width != 1024 || var.height != 600 || var.virtual_width != 1024 ||
        var.virtual_height < 600 || var.xoffset || var.yoffset || var.bpp != 32 ||
        var.grayscale || var.nonstd || var.alpha.length)
        return 0;
    for (unsigned i = 0; i < 3; i++)
        if (var.rgb[i].offset != 16 - i * 8 || var.rgb[i].length != 8 || var.rgb[i].msb_right)
            return 0;
    return 1;
}

static int wait_abs(int value)
{
    return value < 0 ? -value : value;
}

static unsigned wait_pixel(int x, int y, int success)
{
    static const unsigned bars[] = {0xff0000, 0x00ff00, 0x0000ff, 0xffffff};
    if (y < 48)
        return bars[x / 256];
    // Distinguish states by shape even with swapped color channels.
    if (success) {
        if (x >= 320 && x < 704 && wait_abs(y - 448 + wait_abs(x - 448)) <= 32)
            return 0x00ff80;
    } else if (x >= 352 && x < 672 && wait_abs(wait_abs(y - 320) - wait_abs(x - 512)) <= 32) {
        return 0xff3040;
    }
    return 0x102030;
}

static int wait_panel_transfer(long fd, int success)
{
    static unsigned row[1024];
    for (int y = 0; y < 600; y++) {
        for (int x = 0; x < 1024; x++)
            row[x] = wait_pixel(x, y, success);
        if (syscall5(4, fd, (word)row, sizeof(row), 0, 0) != sizeof(row))
            return 0;
    }
    if (syscall5(19, fd, 0, 0, 0, 0) != 0)
        return 0;
    for (int y = 0; y < 600; y++) {
        if (syscall5(3, fd, (word)row, sizeof(row), 0, 0) != sizeof(row))
            return 0;
        for (int x = 0; x < 1024; x++)
            if (row[x] != wait_pixel(x, y, success))
                return 0;
    }
    return 1;
}

static int show_wait_panel(int success)
{
    long fd = syscall5(5, (word)"/dev/fb0", 2, 0, 0, 0);
    if (fd < 0)
        return 0;
    int ok = wait_panel_mode(fd) && wait_panel_transfer(fd, success);
    return syscall5(6, fd, 0, 0, 0, 0) == 0 && ok;
}
