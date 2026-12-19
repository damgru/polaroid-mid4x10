// QEMU-only regression checks for the three provisionally repaired ARM libraries.
// Use the Android 5.1.1 Bionic and FDK ABI, independent of the Android 17 NDK.
extern int write(int, const void *, unsigned);
extern void _exit(int) __attribute__((noreturn));
extern int strcmp(const char *, const char *);
extern int DNSServiceConstructFullName(char *, const char *, const char *, const char *);

extern int pac_ready(void);

struct buffer { int count; void **data; int *kind, *size, *width; };
struct input { int samples, ancillary; };
struct output { int bytes, samples, ancillary; };
extern int aacEncOpen(void **, unsigned, unsigned);
extern int aacEncoder_SetParam(void *, int, unsigned);
extern int aacEncEncode(void *, const struct buffer *, const struct buffer *,
                        const struct input *, struct output *);
extern int aacEncClose(void **);

#define SAY(text) write(1, text "\n", sizeof(text))
#define CHECK(expr) do { if (!(expr)) { SAY("Failed: " #expr); _exit(1); } } while (0)

static void encoder(void)
{
    void *handle = 0;
    CHECK(!aacEncOpen(&handle, 0, 2) && handle);
    CHECK(!aacEncoder_SetParam(handle, 0x0100, 2)); // AAC LC
    CHECK(!aacEncoder_SetParam(handle, 0x0103, 44100));
    CHECK(!aacEncoder_SetParam(handle, 0x0106, 2)); // stereo
    CHECK(!aacEncoder_SetParam(handle, 0x0101, 128000));
    CHECK(!aacEncoder_SetParam(handle, 0x0300, 2)); // ADTS
    CHECK(!aacEncEncode(handle, 0, 0, 0, 0));

    short pcm[2048];
    unsigned char frame[4096];
    void *src = pcm, *dst = frame;
    int sample = 2, byte = 1, audio = 0, bitstream = 3;
    int capacity = sizeof(frame), length = sizeof(pcm);
    struct buffer in = {1, &src, &audio, &length, &sample};
    struct buffer out = {1, &dst, &bitstream, &capacity, &byte};
    struct input args = {2048, 0};
    unsigned frames = 0;
    for (int i = 0; i < 6; i++) {
        for (int j = 0; j < 2048; j++)
            pcm[j] = ((i * 1024 + j / 2) % 100 - 50) * (j & 1 ? -100 : 100);
        struct output result = {0};
        CHECK(!aacEncEncode(handle, &in, &out, &args, &result));
        CHECK(result.samples == 2048);
        if (!result.bytes)
            continue;
        CHECK(result.bytes > 7 && result.bytes <= capacity);
        CHECK(frame[0] == 0xff && (frame[1] & 0xf6) == 0xf0);
        CHECK((frame[2] >> 2) == 0x14 && (frame[2] & 1) == 0 && (frame[3] >> 6) == 2);
        CHECK(((frame[3] & 3) << 11 | frame[4] << 3 | frame[5] >> 5) == result.bytes);
        frames++;
    }
    CHECK(frames >= 3);
    CHECK(!aacEncClose(&handle) && !handle);
}

void _start(void)
{
    char full[1024];
    CHECK(!DNSServiceConstructFullName(full, "test.name", "_http._tcp", "local."));
    CHECK(!strcmp(full, "test\\.name._http._tcp.local."));
    SAY("Stock DNS-SD name verified");

    extern int setenv(const char *, const char *, int);
    CHECK(!setenv("ANDROID_ROOT", "/system", 1));
    CHECK(pac_ready());
    SAY("Stock PAC V8 routes verified");

    encoder();
    SAY("Stock AAC stereo ADTS frames verified");
    _exit(0);
}
