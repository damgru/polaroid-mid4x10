// Fixed API 22 playback-only probe. No recording or volume controls.
#include <SLES/OpenSLES.h>
#include <SLES/OpenSLES_Android.h>
#include <fcntl.h>
#include <signal.h>
#include <string.h>
#include <time.h>
#include <stdio.h>
#include <unistd.h>

#if RATE != 44100 && RATE != 48000
#error Unsupported sample rate
#endif

// Three seconds of zero-valued stereo PCM.
static short silence[3 * RATE * 2];
#define CHECK(expr) do { \
    SLresult rc = (expr); \
    if (rc != SL_RESULT_SUCCESS) { \
        dprintf(1, "OpenSL line %d result %u\n", __LINE__, (unsigned)rc); \
        goto done; \
    } \
} while (0)

// Observe the stock driver's state through read-only kernel interfaces.
// Never dump the GPIO list or touch any pin or mixer setting.
static int read_state(const char *path, char *data, size_t size)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    ssize_t n = read(fd, data, size - 1);
    close(fd);
    if (n <= 0)
        return -1;
    data[n] = 0;
    return 0;
}

enum phase { IDLE, PLAYING, DRAINING };
static int saw_playback;
static int idle;

static int sample(enum phase phase)
{
    static char data[4096];
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) ||
        read_state("/proc/asound/card0/pcm0p/sub0/status", data, sizeof(data)))
        return -1;
    const char *state = strstr(data, "RUNNING") ? "running" :
                        strstr(data, "closed") ? "closed" : "other";
    if (read_state("/sys/kernel/debug/gpio", data, sizeof(data)))
        return -1;
    char *pin = strstr(data, "gpio-30 ");
    if (!pin)
        return -1;
    pin[strcspn(pin, "\n")] = 0;
    if (!strstr(pin, "(spk_ctl ") || (!strstr(pin, "out hi") && !strstr(pin, "out lo")))
        return -1;
    const char *supply = "";
#ifdef OBSERVE_LDO2
    // Stock regulator indices depend on registration order. Check the name
    // before playback and never infer the rail from the index alone.
    static char rail[40];
    if (phase == IDLE &&
        (read_state("/sys/class/regulator/regulator.5/name", rail, sizeof(rail)) ||
         strcmp(rail, "LDO2\n")))
        return -1;
    if (read_state("/sys/class/regulator/regulator.5/state", rail, sizeof(rail)))
        return -1;
    if (!strcmp(rail, "enabled\n"))
        supply = " ldo2=on";
    else if (!strcmp(rail, "disabled\n"))
        supply = " ldo2=off";
    else
        return -1;
#endif
    dprintf(1, "%ld.%03ld pcm=%s speaker=%s%s\n", (long)now.tv_sec,
            now.tv_nsec / 1000000L, state, strstr(pin, "out hi") ? "high" : "low", supply);
    idle = !strcmp(state, "closed") && strstr(pin, "out lo");
    if (phase == IDLE && !idle)
        return -1;
    if (phase == PLAYING && !strcmp(state, "running") && strstr(pin, "out hi")) {
        if (read_state("/proc/asound/card0/pcm0p/sub0/hw_params", data, sizeof(data)) ||
            !strstr(data, "\nformat: S16_LE\n") || !strstr(data, "\nchannels: 2\n") ||
            !strstr(data, "\nrate: 44100 (44100/1)\n") || !strstr(data, "\nperiod_size: 1024\n") ||
            !strstr(data, "\nbuffer_size: 4096\n"))
            return -1;
        saw_playback = 1;
    }
    return 0;
}

static int observe(enum phase phase, unsigned count)
{
    while (count--) {
        if (usleep(100000) || sample(phase))
            return -1;
    }
    return 0;
}

void _start(void)
{
    if (signal(SIGALRM, SIG_DFL) == SIG_ERR)
        _exit(1);
    alarm(15);
    if (sample(IDLE))
        _exit(1);
    int status = 1;
    SLObjectItf engine = NULL, mix = NULL, player = NULL;
    SLEngineItf factory;
    SLPlayItf play;
    SLAndroidSimpleBufferQueueItf queue;
    SLDataLocator_AndroidSimpleBufferQueue buffers = {SL_DATALOCATOR_ANDROIDSIMPLEBUFFERQUEUE, 2};
    SLDataFormat_PCM pcm = {SL_DATAFORMAT_PCM, 2, RATE * 1000, 16, 16,
                            SL_SPEAKER_FRONT_LEFT | SL_SPEAKER_FRONT_RIGHT, SL_BYTEORDER_LITTLEENDIAN};
    SLDataSource source = {&buffers, &pcm};
    const SLInterfaceID interfaces[] = {SL_IID_ANDROIDSIMPLEBUFFERQUEUE};
    const SLboolean required[] = {SL_BOOLEAN_TRUE};
    CHECK(slCreateEngine(&engine, 0, NULL, 0, NULL, NULL));
    CHECK((*engine)->Realize(engine, SL_BOOLEAN_FALSE));
    CHECK((*engine)->GetInterface(engine, SL_IID_ENGINE, &factory));
    CHECK((*factory)->CreateOutputMix(factory, &mix, 0, NULL, NULL));
    CHECK((*mix)->Realize(mix, SL_BOOLEAN_FALSE));
    SLDataLocator_OutputMix output = {SL_DATALOCATOR_OUTPUTMIX, mix};
    SLDataSink sink = {&output, NULL};
    CHECK((*factory)->CreateAudioPlayer(factory, &player, &source, &sink, 1, interfaces, required));
    CHECK((*player)->Realize(player, SL_BOOLEAN_FALSE));
    CHECK((*player)->GetInterface(player, SL_IID_PLAY, &play));
    CHECK((*player)->GetInterface(player, SL_IID_ANDROIDSIMPLEBUFFERQUEUE, &queue));
    CHECK((*queue)->Enqueue(queue, silence, sizeof(silence)));
    CHECK((*play)->SetPlayState(play, SL_PLAYSTATE_PLAYING));
    dprintf(1, "client rate=%d\n", RATE);
    SLmillisecond before, after;
    if (observe(PLAYING, 9))
        goto done;
    CHECK((*play)->GetPosition(play, &before));
    if (observe(PLAYING, 9))
        goto done;
    CHECK((*play)->GetPosition(play, &after));
    dprintf(1, "position_ms=%u,%u\n", (unsigned)before, (unsigned)after);
    CHECK((*play)->SetPlayState(play, SL_PLAYSTATE_STOPPED));
    if (before > 0 && after > before && after <= 3000)
        status = 0;
done:
    if (player) (*player)->Destroy(player);
    if (mix) (*mix)->Destroy(mix);
    if (engine) (*engine)->Destroy(engine);
    if (!status && (observe(DRAINING, 55) || !saw_playback || !idle))
        status = 1;
    _exit(status);
}
