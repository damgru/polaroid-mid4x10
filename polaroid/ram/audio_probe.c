// QEMU only. No PCM writes unless the target is the ALSA loopback card.
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <tinyalsa/asoundlib.h>

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "Audio failure line %d errno %d: %s\n", __LINE__, errno, #test); return 0; \
} } while (0)
#include "guest_module.h"

#ifdef AUDIO_XRUN
#include <sys/ioctl.h>
#include <sound/asound.h>

// Write the entire ring exactly once, then let playback run dry. Silence
// before and after the write is allowed. No HAL or automatic write retry.
static int underrun(unsigned ring)
{
    static uint32_t tx[16384], rx[44100];
    for (unsigned i = 0; i < ring; ++i)
        tx[i] = i + 1;
    struct pcm_config config = {
        .channels = 2, .rate = 44100, .period_size = 1024, .period_count = 128,
        .format = PCM_FORMAT_S16_LE, .start_threshold = 1, .stop_threshold = 131072,
    };
    struct pcm *in = pcm_open(0, 1, PCM_IN, &config);
    config.period_count = ring / 1024;
    config.start_threshold = ring / 2;
    config.stop_threshold = ring;
    struct pcm *out = pcm_open(0, 0, PCM_OUT, &config);
    CHECK(in && out && pcm_is_ready(in) && pcm_is_ready(out));
    CHECK(pcm_get_subdevice(in) == pcm_get_subdevice(out) && pcm_get_buffer_size(out) == ring);
    CHECK(pcm_prepare(out) == 0 && pcm_start(in) == 0);
    int fd = pcm_get_poll_fd(out);
    struct snd_xferi send = { .buf = tx, .frames = ring };
    struct snd_xferi receive = { .buf = rx, .frames = 44100 };
    CHECK(ioctl(fd, SNDRV_PCM_IOCTL_WRITEI_FRAMES, &send) == 0 && send.result == ring);
    CHECK(ioctl(pcm_get_poll_fd(in), SNDRV_PCM_IOCTL_READI_FRAMES, &receive) == 0 &&
          receive.result == 44100);
    struct snd_pcm_status status;
    CHECK(ioctl(fd, SNDRV_PCM_IOCTL_STATUS, &status) == 0 && status.state == SNDRV_PCM_STATE_XRUN);
    pcm_close(out);
    pcm_close(in);

    unsigned start = 0;
    while (start < 44100 && !rx[start])
        ++start;
    CHECK(start + ring <= 44100);
    CHECK(!memcmp(rx + start, tx, ring * sizeof(tx[0])));
    unsigned repeats = 0;
    for (unsigned i = start + ring; i < 44100; ++i) {
        if (rx[i]) {
            CHECK(rx[i] == tx[(i - start) % ring]);
            ++repeats;
        }
    }
    dprintf(1, "ALSA underrun ring=%u repeats=%u\n", ring, repeats);
    return 1;
}
#else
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

#endif

int audio_ready(void)
{
#ifndef AUDIO_XRUN
    CHECK(load("/rk312x_codec.ko"));
#endif
    CHECK(load("/snd-timer.ko") && load("/snd-aloop.ko"));
    char id[32] = {0};
    int fd = open("/sys/class/sound/card0/id", O_RDONLY);
    CHECK(fd >= 0 && read(fd, id, sizeof(id) - 1) > 0);
    close(fd);
    CHECK(!strcmp(id, "Loopback\n"));
    CHECK(mkdir("/dev/snd", 0700) == 0);
    CHECK(node("/sys/class/sound/pcmC0D0p/dev", "/dev/snd/pcmC0D0p"));
    CHECK(node("/sys/class/sound/pcmC0D1c/dev", "/dev/snd/pcmC0D1c"));
#ifdef AUDIO_XRUN
    CHECK(underrun(4096) && underrun(16384));
    dprintf(1, "ALSA forced underruns verified\n");
#else
    CHECK(stereo(44100) && stereo(48000));
    dprintf(1, "MIDB147PCE51: tinyalsa stereo loopback verified at 44100 and 48000 Hz\n");
#endif
    return 1;
}
