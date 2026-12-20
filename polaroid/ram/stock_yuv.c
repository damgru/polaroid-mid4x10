// Standalone ARM32 probe. Synthetic input only, no display or camera access.
#include <asm/hwcap.h>
#include <libyuv/convert_argb.h>
#include <libyuv/row.h>
#include <asm/unistd.h>
#include <sys/auxv.h>
#include <unistd.h>

enum { WIDTH = 1024, HEIGHT = 600 };
static uint8_t y[WIDTH], u[WIDTH / 2], v[WIDTH / 2];
static uint8_t reference[4 * WIDTH], neon[4 * WIDTH];

#ifdef FREESTANDING
// Linux ARM EABI. Read the hardware flags from the initial process stack.
__attribute__((naked, noreturn)) void _start(void)
{
    __asm__ volatile("mov r0, sp\nbl run_probe\nmov r7, #1\nsvc #0");
}

static long emit(const char *data, unsigned size)
{
    register unsigned r0 __asm__("r0") = STDOUT_FILENO;
    register const char *r1 __asm__("r1") = data;
    register unsigned r2 __asm__("r2") = size;
    register unsigned r7 __asm__("r7") = __NR_write;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory", "cc");
    return (long)r0;
}

int run_probe(const unsigned *stack)
{
    const unsigned *aux = stack + *stack + 2;
    while (*aux++)
        ;
    unsigned caps = 0, page = 0;
    for (; aux[0] != AT_NULL; aux += 2) {
        if (aux[0] == AT_HWCAP)
            caps = aux[1];
        if (aux[0] == AT_PAGESZ)
            page = aux[1];
    }
    if (!(caps & HWCAP_NEON) || page != 4096)
        return 1;
#else
int main(void)
{
    if (!(getauxval(AT_HWCAP) & HWCAP_NEON) || getauxval(AT_PAGESZ) != 4096)
        return 1;
#endif
    for (unsigned row = 0; row < HEIGHT; ++row) {
        for (unsigned x = 0; x < WIDTH; ++x)
            y[x] = x + row * 7;
        for (unsigned x = 0; x < WIDTH / 2; ++x) {
            u[x] = row + x * 3;
            v[x] = row * 5 - x;
        }
        for (unsigned i = 0; i < sizeof(neon); ++i)
            neon[i] = 0;
        I422ToARGBRow_C(y, u, v, reference, &kYuvI601Constants, WIDTH);
        I422ToARGBRow_NEON(y, u, v, neon, &kYuvI601Constants, WIDTH);
        for (unsigned i = 0; i < sizeof(neon); ++i)
            if (reference[i] != neon[i])
                return 2;
        for (unsigned x = 0; x < WIDTH; ++x)
            if (neon[x * 4 + 3] != 255)
                return 3;
    }
#ifdef FREESTANDING
    static const char ok[] = "ARM32 standalone libyuv NEON BT.601 1024x600 verified\n";
    return emit(ok, sizeof(ok) - 1) == sizeof(ok) - 1 ? 0 : 4;
#else
    static const char ok[] = "ARM32 Bionic libyuv NEON BT.601 1024x600 verified\n";
    return write(STDOUT_FILENO, ok, sizeof(ok) - 1) == sizeof(ok) - 1 ? 0 : 4;
#endif
}
