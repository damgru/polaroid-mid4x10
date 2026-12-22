// Freestanding ARM EABI calls for initramfs programs.
#pragma once
typedef unsigned long word;

static long syscall5(word nr, word a, word b, word c, word d, word e)
{
    register word r0 __asm__("r0") = a;
    register word r1 __asm__("r1") = b;
    register word r2 __asm__("r2") = c;
    register word r3 __asm__("r3") = d;
    register word r4 __asm__("r4") = e;
    register word r7 __asm__("r7") = nr;
    __asm__ volatile("svc 0" : "+r"(r0)
                     : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r7)
                     : "memory", "cc");
    return (long)r0;
}

static long emit(long fd, const char *text)
{
    word size = 0;
    while (text[size])
        size++;
    while (size) {
        long written = syscall5(4, fd, (word)text, size, 0, 0);
        if (written <= 0)
            return written;
        text += written;
        size -= written;
    }
    return 1;
}

static void say(const char *text)
{
    emit(1, text);
}
