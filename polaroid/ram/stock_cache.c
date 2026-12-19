// Fixed stock system files only. No block access, file writes or CLI arguments.
// ARM EABI numbers from arch/arm/tools/syscall.tbl. Compile without libc.
typedef unsigned long word;

static long call(word nr, word a, word b, word c, word d, word e, word f)
{
    register word r0 __asm__("r0") = a;
    register word r1 __asm__("r1") = b;
    register word r2 __asm__("r2") = c;
    register word r3 __asm__("r3") = d;
    register word r4 __asm__("r4") = e;
    register word r5 __asm__("r5") = f;
    register word r7 __asm__("r7") = nr;
    __asm__ volatile("svc 0" : "+r"(r0)
                     : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r5), "r"(r7)
                     : "memory", "cc");
    return (long)r0;
}

static const struct {
    const char *path;
    word length;
    word pages[4];
} files[] = {
    {"/system/app/GmsCore/GmsCore.apk", 49520564, {686, 2701, 9863, 9960}},
    {"/system/app/LatinIME/LatinIME.apk", 17547747, {3799}},
    {"/system/app/Music2/Music2.apk", 15504486, {532, 534}},
    {"/system/app/WebViewGoogle/lib/arm/libwebviewchromium.so", 29351752, {6255}},
    {"/system/lib/libmdnssd.so", 21688, {3}},
    {"/system/lib/libpac.so", 3969228, {396}},
    {"/system/lib/libstagefright_soft_aacenc.so", 288012, {69}},
    {"/system/priv-app/Velvet/Velvet.apk", 30702926, {2573, 3594}},
    {"/system/usr/srec/en-US/rescoring_lm", 10659152, {1538}},
};

static void emit(const void *src, word len)
{
    const char *data = src;
    while (len) {
        long sent = call(4, 1, (word)data, len, 0, 0, 0);
        if (sent <= 0)
            call(1, 1, 0, 0, 0, 0, 0);
        data += sent;
        len -= sent;
    }
}

static void probe(long fd, word page)
{
    // mmap2 with PROT_READ, MAP_PRIVATE. No MAP_POPULATE or read-ahead.
    word addr = call(192, 0, 4096, 1, 2, fd, page);
    if (addr >= (word)-4095) {
        emit("E", 1);
        return;
    }
    unsigned char resident = 0;
    if (call(220, addr, 4096, 1, 0, 0, 0) || // MADV_RANDOM
        call(219, addr, 4096, (word)&resident, 0, 0, 0)) {
        emit("E", 1);
    } else if (!(resident & 1)) {
        emit("-", 1);
    } else {
#ifdef COPY_RESIDENT
        // mincore is a snapshot. Eviction can still race the copy.
        emit("P", 1);
        emit((const void *)addr, 4096);
#else
        emit("R", 1);
#endif
    }
    call(91, addr, 4096, 0, 0, 0, 0);
}

void _start(void)
{
    emit("CACHE1:", 7);
    for (word i = 0; i < sizeof(files) / sizeof(files[0]); ++i) {
        long fd = call(5, (word)files[i].path, 1 << 15, 0, 0, 0, 0); // O_RDONLY | O_NOFOLLOW
        long length = fd < 0 ? -1 : call(19, fd, 0, 2, 0, 0, 0);
        for (word j = 0; j < 4 && files[i].pages[j]; ++j) {
            if ((word)length == files[i].length)
                probe(fd, files[i].pages[j]);
            else
                emit("E", 1);
        }
        if (fd >= 0)
            call(6, fd, 0, 0, 0, 0, 0);
    }
    emit(":END\n", 5);
    call(1, 0, 0, 0, 0, 0, 0);
}
