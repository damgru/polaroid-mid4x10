// Isolated QEMU fixture only. The existing "play" service runs AudioRecord as shell.
// The graphics service injects generated stereo into the reverse ALSA loopback path.
// Neither service stores captured audio or sends it to the log.
#include <aaudio/AAudio.h>
#include <android/binder_process.h>
// The platform header uses the C++ name before defining a C typedef.
typedef struct AServiceManager_NotificationRegistration AServiceManager_NotificationRegistration;
#include <android/binder_manager.h>
#include <android/log.h>
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/system_properties.h>
#include <time.h>
#include <unistd.h>
#include <sound/asound.h>
#include <tinyalsa/asoundlib.h>
#include "sequence.h"
#define READY "debug.mid4x10.record_ready"
#define LOG(...) __android_log_print(ANDROID_LOG_INFO, "MID4X10Record", __VA_ARGS__)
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

// QEMU fixture only. Do not start a recorder outside the Loopback experiment.
static int has_prefix(const char *file, const char *prefix)
{
    FILE *f = fopen(file, "re");
    if (!f)
        return 0;
    char line[512];
    int found = 0;
    while (fgets(line, sizeof line, f)) {
        if (!strncmp(line, prefix, strlen(prefix))) {
            found = 1;
            break;
        }
    }
    fclose(f);
    return found;
}

int main(int argc, char **argv)
{
    CHECK(getuid() == 2000);
    ABinderProcess_startThreadPool();
    wait_services();
    if (argc == 2 && !strcmp(argv[1], "wait")) {
        CHECK(__system_property_set(READY, "0") == 0);
        LOG("gate ready");
        return 0;
    }
    CHECK(argc == 2 && !strcmp(argv[1], "vm-record"));
    // The test kernel uses the generic ARM virt machine, not ROCKCHIP.
    CHECK(has_prefix("/proc/cpuinfo", "Hardware\t: Generic DT based system\n"));
    CHECK(has_prefix("/proc/modules", "snd_aloop "));
    alarm(80);
    prepare_tones();
    CHECK(AAudio_setMMapPolicy(AAUDIO_POLICY_NEVER) == AAUDIO_OK);
    AAudioStreamBuilder *builder = NULL;
    CHECK(AAudio_createStreamBuilder(&builder) == AAUDIO_OK);
    AAudioStreamBuilder_setDirection(builder, AAUDIO_DIRECTION_INPUT);
    AAudioStreamBuilder_setPackageName(builder, "com.android.shell");
    AAudioStreamBuilder_setSampleRate(builder, SAMPLE_RATE);
    AAudioStreamBuilder_setChannelCount(builder, 2);
    AAudioStreamBuilder_setFormat(builder, AAUDIO_FORMAT_PCM_I16);
    AAudioStreamBuilder_setSharingMode(builder, AAUDIO_SHARING_MODE_SHARED);
    AAudioStreamBuilder_setPerformanceMode(builder, AAUDIO_PERFORMANCE_MODE_NONE);
    AAudioStreamBuilder_setInputPreset(builder, AAUDIO_INPUT_PRESET_VOICE_RECOGNITION);
    AAudioStreamBuilder_setBufferCapacityInFrames(builder, 32768);
    AAudioStream *stream = NULL;
    aaudio_result_t result = AAudioStreamBuilder_openStream(builder, &stream);
    LOG("AAudio input open %s", AAudio_convertResultToText(result));
    AAudioStreamBuilder_delete(builder);
    CHECK(result == AAUDIO_OK);
    CHECK(!AAudioStream_isMMapUsed(stream) &&
          AAudioStream_getDirection(stream) == AAUDIO_DIRECTION_INPUT &&
          AAudioStream_getSampleRate(stream) == SAMPLE_RATE &&
          AAudioStream_getChannelCount(stream) == 2 &&
          AAudioStream_getFormat(stream) == AAUDIO_FORMAT_PCM_I16);
    result = AAudioStream_requestStart(stream);
    LOG("AudioRecord start %s", AAudio_convertResultToText(result));
    CHECK(result == AAUDIO_OK);
    struct sequence seq = {0};
    Frame block[BLOCK_FRAMES];
    int short_reads = 0, zeros = 0, tones = 0, filled = 0;
    int streak = 0, best = 0;
    // Bound the observation and assemble partial reads without inventing silence.
    // scan() retains only the previous/current window and decoded marker metadata.
    while (seq.reads < 3300) {
        int need = BLOCK_FRAMES - filled;
        int n = AAudioStream_read(stream, block + filled, need, 2000000000LL);
        if (n <= 0)
            LOG("input read returned %d", n);
        CHECK(n > 0 && n <= need);
        filled += n;
        if (filled < BLOCK_FRAMES) {
            short_reads++;
            continue;
        }
        filled = 0;
        int quiet = 1;
        for (int i = 0; i < BLOCK_FRAMES; ++i)
            quiet &= !(block[i][0] || block[i][1]);
        zeros += quiet;
        tones += matches_tones(block);
        int old = seq.unique + seq.repeated;
        scan(&seq, block);
        if (seq.reads == 1) {
            LOG("first input block via AudioRecord");
            CHECK(__system_property_set(READY, "1") == 0);
        }
        if (seq.unique + seq.repeated > old && old < (int)(sizeof seq.ids / sizeof seq.ids[0])) {
            streak = old && seq.ids[old] == seq.ids[old - 1] + 1 &&
                             seq.positions[old] == seq.positions[old - 1] + BLOCK_FRAMES
                         ? streak + 1
                         : 1;
            if (streak > best)
                best = streak;
        }
    }
    CHECK(__system_property_set(READY, "0") == 0);
    int xruns = AAudioStream_getXRunCount(stream);
    CHECK(AAudioStream_requestStop(stream) == AAUDIO_OK);
    CHECK(AAudioStream_close(stream) == AAUDIO_OK);
    LOG("blocks=%d zero=%d short=%d tones=%d unique=%d repeated=%d jumps=%d spacing=%d best=%d "
        "xruns=%d",
        seq.reads, zeros, short_reads, tones, seq.unique, seq.repeated, seq.jumps, seq.spacing,
        best, xruns);
    CHECK(seq.unique == PACKETS && !seq.repeated && !seq.jumps && !seq.spacing && best == PACKETS &&
          xruns == 0);
    LOG("PASS AudioRecord indexed input");
    return 0;
}
#else
#include "record_ready.h"

int main(void)
{
    CHECK(getuid() == 1003);
    int fd = open("/dev/snd/controlC0", O_RDONLY | O_CLOEXEC);
    struct snd_ctl_card_info info = {0};
    CHECK(fd >= 0 && ioctl(fd, SNDRV_CTL_IOCTL_CARD_INFO, &info) == 0);
    close(fd);
    CHECK(!strcmp((char *)info.driver, "Loopback"));
    prepare_tones();
    // One raw transfer with zero padding on both sides. No write retries.
    static Frame tx[2 * SAMPLE_RATE];
    for (int i = 0; i < PACKETS; ++i)
        encode(tx + SAMPLE_RATE / 2 + i * BLOCK_FRAMES, i);
    struct pcm_config config = {.rate = SAMPLE_RATE,
                                .channels = 2,
                                .format = PCM_FORMAT_S16_LE,
                                .period_size = 1024,
                                .period_count = 128,
                                .start_threshold = 2 * SAMPLE_RATE,
                                .stop_threshold = 131072};
    LOG("Loopback input stimulus armed");
    CHECK(wait_for_input());
    LOG("input ready, starting stimulus");
    struct pcm *out = pcm_open(0, 1, PCM_OUT | PCM_NORESTART, &config);
    CHECK(out && pcm_is_ready(out) && pcm_get_buffer_size(out) == 131072 && pcm_prepare(out) == 0);
    struct snd_xferi x = {.buf = tx, .frames = 2 * SAMPLE_RATE};
    int rc = ioctl(pcm_get_poll_fd(out), SNDRV_PCM_IOCTL_WRITEI_FRAMES, &x);
    LOG("ALSA 0,1 PCM_OUT rc=%d frames=%ld errno=%d", rc, (long)x.result, rc < 0 ? errno : 0);
    CHECK(rc == 0 && x.result == 2 * SAMPLE_RATE);
    // Drain while playback still owns the frames instead of leaving an empty
    // running PCM to underrun at the end of the trailing silence.
    CHECK(ioctl(pcm_get_poll_fd(out), SNDRV_PCM_IOCTL_DRAIN) == 0);
    LOG("ALSA 0,1 PCM_OUT drained");
    pcm_close(out);
    return 0;
}
#endif
