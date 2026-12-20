// QEMU-only. Run the AudioTrack client and ALSA receiver as separate services.
#include <aaudio/AAudio.h>
#include <android/binder_process.h>
// The platform header uses the C++ name before defining a C typedef.
typedef struct AServiceManager_NotificationRegistration AServiceManager_NotificationRegistration;
#include <android/binder_manager.h>
#include <android/log.h>
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#include <sound/asound.h>
#include <tinyalsa/asoundlib.h>
#include "sequence.h"
#define LOG(...) __android_log_print(ANDROID_LOG_INFO, "MID4X10Audio", __VA_ARGS__)
#define CHECK(x)                                                                                   \
    do {                                                                                           \
        if (!(x)) {                                                                                \
            LOG("FAIL %s line %d", #x, __LINE__);                                                  \
            return 1;                                                                              \
        }                                                                                          \
    } while (0)
#ifdef PLAYBACK
static int available(const char *name)
{
    AIBinder *service = AServiceManager_checkService(name);
    if (!service)
        return 0;
    AIBinder_decStrong(service);
    return 1;
}

#include "gate.h"

int main(int argc, char **argv)
{
    CHECK(getuid() == 2000);
    ABinderProcess_startThreadPool();
    wait_services();
    if (argc == 2 && !strcmp(argv[1], "wait")) {
        LOG("gate ready, handing off to ALSA verifier");
        return 0;
    }
    CHECK(argc == 1);
    prepare_tones();
    // Give the independent verifier time to capture a silent baseline.
    sleep(10);
    CHECK(AAudio_setMMapPolicy(AAUDIO_POLICY_NEVER) == AAUDIO_OK);
    AAudioStreamBuilder *builder = NULL;
    CHECK(AAudio_createStreamBuilder(&builder) == AAUDIO_OK);
    AAudioStreamBuilder_setDirection(builder, AAUDIO_DIRECTION_OUTPUT);
    AAudioStreamBuilder_setSampleRate(builder, SAMPLE_RATE);
    AAudioStreamBuilder_setChannelCount(builder, 2);
    AAudioStreamBuilder_setFormat(builder, AAUDIO_FORMAT_PCM_I16);
    AAudioStreamBuilder_setSharingMode(builder, AAUDIO_SHARING_MODE_SHARED);
    AAudioStreamBuilder_setPerformanceMode(builder, AAUDIO_PERFORMANCE_MODE_NONE);
    AAudioStreamBuilder_setUsage(builder, AAUDIO_USAGE_MEDIA);
    AAudioStream *stream = NULL;
    aaudio_result_t result = AAudioStreamBuilder_openStream(builder, &stream);
    LOG("AAudio open %s", AAudio_convertResultToText(result));
    CHECK(result == AAUDIO_OK);
    AAudioStreamBuilder_delete(builder);
    CHECK(!AAudioStream_isMMapUsed(stream) && AAudioStream_getSampleRate(stream) == SAMPLE_RATE &&
          AAudioStream_getChannelCount(stream) == 2 &&
          AAudioStream_getFormat(stream) == AAUDIO_FORMAT_PCM_I16);
    CHECK(AAudioStream_requestStart(stream) == AAUDIO_OK);
    LOG("writing AudioTrack 44100 Hz stereo");
    int total = 0;
#ifdef INDEXED_AUDIO
    Frame block[BLOCK_FRAMES];
#else
    Frame *block = pattern;
#endif
    while (total < PACKETS * BLOCK_FRAMES) {
#ifdef INDEXED_AUDIO
        if (total % BLOCK_FRAMES == 0)
            encode(block, total / BLOCK_FRAMES);
#endif
        int count = AAudioStream_write(stream, block + total % BLOCK_FRAMES,
                                       BLOCK_FRAMES - total % BLOCK_FRAMES, 5000000000LL);
        if (count <= 0)
            LOG("write failure %d after %d", count, total);
        CHECK(count > 0);
        total += count;
    }
    LOG("AudioTrack frames=%d", total);
    sleep(3);
#ifdef AUDIO_POSITIONS
    struct timespec begin, finish;
    CHECK(clock_gettime(CLOCK_MONOTONIC, &begin) == 0);
#endif
    CHECK(AAudioStream_requestStop(stream) == AAUDIO_OK);
#ifdef AUDIO_POSITIONS
    CHECK(clock_gettime(CLOCK_MONOTONIC, &finish) == 0);
    LOG("stop before=%lld after=%lld", (long long)begin.tv_sec * 1000000000 + begin.tv_nsec,
        (long long)finish.tv_sec * 1000000000 + finish.tv_nsec);
#endif
    AAudioStream_close(stream);
    return 0;
}
#else
#include "capture.h"
int main(void)
{
    LOG("checking loopback");
    int fd = open("/dev/snd/controlC0", O_RDONLY | O_CLOEXEC);
    struct snd_ctl_card_info info = {0};
    CHECK(fd >= 0 && ioctl(fd, SNDRV_CTL_IOCTL_CARD_INFO, &info) == 0);
    close(fd);
    CHECK(!strcmp((char *)info.driver, "Loopback"));
    prepare_tones();
    // snd-aloop connects playback on device 0 to capture on device 1.
    struct detector d = {0};
#ifdef INDEXED_AUDIO
    struct sequence seq = {0};
#endif
    int16_t samples[BLOCK_FRAMES][2];
    for (int attempt = 1; attempt <= 40 && d.blocks < 18000; ++attempt) {
        if (attempt > 1)
            usleep(100000);
        // Nearly three seconds of scheduling headroom. Fail on overrun
        // instead of tinyalsa's default capture threshold of ten buffers.
        struct pcm_config config = {.rate = SAMPLE_RATE,
                                    .channels = 2,
                                    .format = PCM_FORMAT_S16_LE,
                                    .period_size = 1024,
                                    .period_count = 128,
                                    .start_threshold = 1,
                                    .stop_threshold = 1024 * 128};
        struct pcm *in = pcm_open(0, 1, PCM_IN, &config);
        if (!in || !pcm_is_ready(in) || pcm_start(in) < 0) {
            LOG("ALSA open/start attempt=%d errno=%d %s", attempt, errno,
                in ? pcm_get_error(in) : "no handle");
            if (in)
                pcm_close(in);
            continue;
        }
        while (d.blocks < 18000) {
            // pcm_read hides both short transfers and EPIPE. Use the same
            // hardware ioctl so neither can produce a false five-block run.
            struct snd_xferi x = {.buf = samples, .frames = BLOCK_FRAMES};
            int rc = ioctl(pcm_get_poll_fd(in), SNDRV_PCM_IOCTL_READI_FRAMES, &x);
            if (rc < 0 || x.result != BLOCK_FRAMES) {
                int err = rc < 0 ? errno : 0;
                observe(&d, 0, 0);
#ifdef INDEXED_AUDIO
                memset(seq.window, 0, sizeof seq.window);
#endif
                LOG("ALSA read attempt=%d blocks=%d rc=%d result=%ld errno=%d %s",
                    attempt, d.blocks, rc, (long)x.result, err, strerror(err));
                break;
            }
#ifdef INDEXED_AUDIO
            scan(&seq, samples);
#endif
            int matched = matches_tones(samples);
            if (!d.blocks) {
                CHECK(!matched);
                LOG("ALSA 0,1 ready");
            }
            if (observe(&d, 1, matched)) {
#ifdef INDEXED_AUDIO
                for (int i = 0; i < seq.unique + seq.repeated && i < 256; i++)
                    LOG("packet id=%d frame=%d", seq.ids[i], seq.positions[i]);
                LOG("sequence unique=%d missing=%d repeats=%d ring4096=%d jumps=%d spacing=%d",
                    seq.unique, PACKETS - seq.unique, seq.repeated, seq.ring, seq.jumps, seq.spacing);
#endif
                LOG("capture matched=%d span=%d tail=%d", d.matched, d.last - d.first + 1, d.tail);
                LOG("PASS ALSA 0,1 stereo 1100/1700 Hz consecutive=%d gaps=%d", d.best, d.gaps);
                pcm_close(in);
                return 0;
            }
            if (matched && d.matched == 1)
                LOG("first stereo block");
            if (d.blocks % 3000 == 0)
                LOG("waiting for signal, best=%d gaps=%d", d.best, d.gaps);
        }
        pcm_close(in);
    }
    LOG("FAIL no signal, best=%d blocks=%d gaps=%d", d.best, d.blocks, d.gaps);
    return 1;
}
#endif
