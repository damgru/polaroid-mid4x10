// SPDX-License-Identifier: GPL-2.0-only
// Host test of the patched MID callbacks. No register or GPIO access.
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include "rk312x_codec.h"

struct snd_soc_dai;
struct snd_kcontrol;
struct snd_pcm_substream { int stream; };
struct snd_ctl_elem_value {
	union {
		struct { unsigned int item[1]; } enumerated;
		struct { long value[1]; } integer;
	} value;
};

struct snd_soc_component { int dummy; };
struct platform_device { int dummy; };
static struct rk312x_codec_priv {
	struct snd_soc_component *component;
	int playback_active, capture_active, rk312x_for_mid, is_rk3128, codec_hp_det, gpio_debug;
	int spk_ctl_gpio, hp_ctl_gpio, mute_delayed_work, hpdet_work;
	int playback_path, capture_path, voice_call_path, pm_error;
	unsigned int spk_volume, hp_volume, capture_volume;
	bool capture_fault, playback_fault;
} mid = { .rk312x_for_mid = 1 }, *rk312x_priv = &mid;
static int capture_delayed_work, rk312x_codec_work_capture_type;
static int controls_result, reset_value, writes;
static const unsigned int rk312x_reg_defaults[] = {3};
#define SNDRV_PCM_STREAM_PLAYBACK 0
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define dev_err(...) ((void)0)
#define snd_soc_component_update_bits(...) assert(0)
#define usleep_range(...) ((void)0)
#define RK312x_CODEC_WORK_NULL 0
#define DBG(...)
#define dbg_codec(...)
#define mdelay(...)
#define snd_soc_component_get_drvdata(...) (&mid)
#define snd_soc_dapm_force_bias_level(...) ((void)0)
#define snd_soc_component_read(...) reset_value
#define snd_soc_add_component_controls(...) controls_result
#define INIT_DELAYED_WORK(work, fn) assert(!*(work))
#define msecs_to_jiffies(ms) (ms)
#define cancel_delayed_work_sync(work) (*(work) = 0)
#define gpiod_set_value(...) assert(0)
#define regmap_read(...) assert(0)
#define regmap_write(map, reg, val) write_codec(reg, val)
#define snd_soc_component_write(component, reg, val) write_codec(reg, val)

static int init_writes, fail_at, second_failure;
static unsigned int trace[64][2];

static void queue_pending_work(void)
{
	assert(mid.component && init_writes == 4);
	assert(!mid.capture_fault && mid.capture_path == MIC_OFF);
	assert(!mid.playback_fault && mid.playback_path == OFF);
	assert(!mid.pm_error && mid.voice_call_path == OFF);
	mid.mute_delayed_work = mid.hpdet_work = capture_delayed_work = 1;
	rk312x_codec_work_capture_type = 1;
}

static int write_codec(int reg, int value)
{
	assert(!mid.mute_delayed_work && !mid.hpdet_work && !capture_delayed_work);
	assert(rk312x_codec_work_capture_type == RK312x_CODEC_WORK_NULL);
	if (!mid.component) {
		static const int expected[] = {0, 0x43, 0x1e, 0x3e};
		if (fail_at && init_writes >= fail_at) {
			assert(reg == RK312x_RESET && init_writes < fail_at + 2);
			assert(value == (init_writes == fail_at ? 0xfc : 3));
		} else {
			assert(init_writes < 4 && value == expected[init_writes]);
			assert(reg == (init_writes < 2 ? RK312x_RESET : RK312x_SELECT_CURRENT));
		}
		return ++init_writes == fail_at ? -EIO : 0;
	}
	assert(writes < ARRAY_SIZE(trace));
	trace[writes][0] = reg;
	trace[writes++][1] = value;
	if (writes == fail_at)
		return -ETIMEDOUT;
	return writes == second_failure ? -EIO : 0;
}

#include "callbacks.inc"

static void check_suspend(struct snd_soc_component *component, int fault, int second)
{
	struct snd_ctl_elem_value playback = {0}, capture = {0}, voice = {0};
	struct snd_pcm_substream stream = {0};
	const int down = RK312x_CODEC_PLAYBACK_POWER_DOWN_LIST_LEN +
			 RK312x_CODEC_CAPTURE_POWER_DOWN_LIST_LEN;
	const int expected = fault ? -ETIMEDOUT : 0;

	writes = 0;
	playback.value.enumerated.item[0] = SPK_PATH;
	capture.value.enumerated.item[0] = Main_Mic;
	assert(rk312x_playback_path_put(NULL, &playback) == 1);
	assert(rk312x_capture_path_put(NULL, &capture) == 1);
	assert(writes == 44);
	if (!fault)
		mid.voice_call_path = RCV;
	writes = 0;
	fail_at = fault;
	second_failure = second;
	assert(rk312x_suspend(component) == expected);
	assert(mid.playback_path == OFF && mid.capture_path == MIC_OFF);
	assert(mid.voice_call_path == OFF && mid.pm_error == expected);
	assert(writes == (fault > down ? fault : second > down ? second : down + 4));
	assert(trace[0][0] == 0xb0 && trace[13][0] == 0x9c);
	assert(trace[down][0] == RK312x_RESET && trace[down][1] == 0);
	if (writes == down + 4) {
		assert(trace[down + 1][0] == RK312x_RESET && trace[down + 1][1] == 0x43);
		assert(trace[down + 2][0] == RK312x_SELECT_CURRENT && trace[down + 2][1] == 0x1e);
		assert(trace[down + 3][0] == RK312x_SELECT_CURRENT && trace[down + 3][1] == 0x3e);
	}
	writes = fail_at = second_failure = 0;
	assert(rk312x_resume(component) == expected);
	assert(rk312x_startup(&stream, NULL) == expected);
	stream.stream = 1;
	assert(rk312x_startup(&stream, NULL) == expected);
	assert(rk312x_voice_call_path_put(NULL, &voice) == expected);
	assert(rk312x_voice_call_path_get(NULL, &voice) == expected);
	assert(rk312x_playback_path_get(NULL, &playback) == expected);
	assert(rk312x_capture_path_get(NULL, &capture) == expected);
	if (fault) {
		assert(rk312x_playback_path_put(NULL, &playback) == expected);
		assert(rk312x_capture_path_put(NULL, &capture) == expected);
		assert(!writes);
		assert(!rk312x_suspend(component) && writes == down + 4);
		writes = 0;
		assert(!rk312x_resume(component));
	} else {
		assert(playback.value.enumerated.item[0] == OFF);
		assert(capture.value.enumerated.item[0] == MIC_OFF);
	}
	assert(!writes && !mid.pm_error);
}

int main(void)
{
	struct snd_soc_component component = {0};

	assert(rk312x_probe(&component) == -ENODEV);
	assert(!mid.component && !init_writes);
	reset_value = 3;
	controls_result = -ENOMEM;
	assert(rk312x_probe(&component) == -ENOMEM);
	assert(!mid.component && !init_writes);
	rk312x_platform_shutdown(NULL);
	assert(!writes);

	controls_result = 0;
	int *unsupported[] = {&mid.gpio_debug, &mid.codec_hp_det, &mid.is_rk3128,
			      &mid.rk312x_for_mid};
	for (size_t i = 0; i < sizeof(unsupported) / sizeof(*unsupported); i++) {
		*unsupported[i] ^= 1;
		assert(rk312x_probe(&component) == -EINVAL);
		assert(!mid.component && !init_writes);
		*unsupported[i] ^= 1;
	}

	for (fail_at = 1; fail_at <= 4; fail_at++) {
		init_writes = 0;
		assert(rk312x_probe(&component) == -EIO);
		assert(!mid.component && init_writes == fail_at + 2);
		rk312x_platform_shutdown(NULL);
		assert(!writes);
	}
	fail_at = 0;
	mid.playback_path = mid.capture_path = 1;
	mid.capture_fault = mid.playback_fault = true;
	mid.voice_call_path = RCV;
	mid.pm_error = -EIO;
	init_writes = 0;
	assert(!rk312x_probe(&component));
	queue_pending_work();
	assert(!rk312x_suspend(&component));
	assert(writes == 17 && init_writes == 4);
	assert(!rk312x_resume(&component) && writes == 17);
	for (int i = 0; i <= 33; ++i)
		check_suspend(&component, i, 0);
	check_suspend(&component, 1, 14);
	check_suspend(&component, 14, 30);
	/* Separate the ADC guards from the voice path and prior PM failures. */
	for (int i = 0; i < 4; ++i) {
		mid.capture_path = i == 0 ? Hands_Free_Mic : i == 1 ? BT_Sco_Mic : MIC_OFF;
		mid.capture_fault = i == 2;
		mid.voice_call_path = i == 3 ? RCV : OFF;
		assert(!rk312x_suspend(&component));
		assert(writes == (i == 1 ? 17 : 33));
		writes = 0;
		assert(!rk312x_resume(&component) && !writes);
		assert(!mid.capture_fault && mid.capture_path == MIC_OFF);
		assert(mid.voice_call_path == OFF);
	}
	rk312x_remove(&component);
	assert(!mid.component && writes == 2);
	assert(rk312x_suspend(&component) == -ENODEV);
	assert(rk312x_resume(&component) == -ENODEV);

	init_writes = 0;
	assert(!rk312x_probe(&component));
	queue_pending_work();
	rk312x_remove(&component);
	assert(!mid.component && init_writes == 4 && writes == 4);
	rk312x_platform_shutdown(NULL);
	assert(writes == 4);

	init_writes = 0;
	assert(!rk312x_probe(&component));
	queue_pending_work();
	rk312x_platform_shutdown(NULL);
	assert(init_writes == 4 && writes == 6);
	return 0;
}
