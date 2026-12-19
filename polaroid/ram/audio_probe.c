// QEMU only. No PCM writes unless the target is the ALSA loopback card.
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <tinyalsa/asoundlib.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "Audio failure line %d errno %d: %s\n", __LINE__, errno, #test); return 0; \
} } while (0)
#include "guest_module.h"

static int stereo(unsigned rate)
{
    struct pcm_config config = {
        .channels = 2, .rate = rate, .period_size = 1024, .period_count = 8,
        .format = PCM_FORMAT_S16_LE, .start_threshold = 4096,
    };
    static int16_t samples[8192][2], recorded[4096][2];
    for (int i = 0; i < 8192; ++i) {
        samples[i][0] = i + 1;
        samples[i][1] = -2 * (i + 1);
    }
    memset(recorded, 0, sizeof(recorded));
    struct pcm *out = pcm_open(0, 0, PCM_OUT | PCM_NORESTART, &config);
    struct pcm *in = pcm_open(0, 1, PCM_IN | PCM_NORESTART, &config);
    CHECK(pcm_is_ready(out) && pcm_is_ready(in));
    CHECK(pcm_get_subdevice(in) == pcm_get_subdevice(out));
    CHECK(pcm_prepare(out) == 0 && pcm_start(in) == 0);
    CHECK(pcm_writei(out, samples, 8192) == 8192);
    CHECK(pcm_readi(in, recorded, 4096) == 4096);
    pcm_close(in);
    pcm_close(out);

    // Independent start times can add silence. Require a whole exact period.
    int first = 0;
    while (first < 4096 && !recorded[first][0] && !recorded[first][1])
        ++first;
    CHECK(first <= 3072);
    CHECK(memcmp(samples, recorded + first, 1024 * sizeof(samples[0])) == 0);
    return 1;
}

int audio_ready(void)
{
    CHECK(load("/rk312x_codec.ko"));
    CHECK(load("/snd-timer.ko") && load("/snd-aloop.ko"));
    char id[32] = {0};
    int fd = open("/sys/class/sound/card0/id", O_RDONLY);
    CHECK(fd >= 0 && read(fd, id, sizeof(id) - 1) > 0);
    close(fd);
    CHECK(!strcmp(id, "Loopback\n"));
    CHECK(mkdir("/dev/snd", 0700) == 0);
    CHECK(node("/sys/class/sound/pcmC0D0p/dev", "/dev/snd/pcmC0D0p"));
    CHECK(node("/sys/class/sound/pcmC0D1c/dev", "/dev/snd/pcmC0D1c"));
    CHECK(stereo(44100) && stereo(48000));
    dprintf(1, "MIDB147PCE51: tinyalsa stereo loopback verified at 44100 and 48000 Hz\n");
    return 1;
}
