// SPDX-License-Identifier: GPL-2.0-only
// Host test of the patched MID callbacks. No register or GPIO access.
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>

struct snd_soc_component { int dummy; };
struct platform_device { int dummy; };
static struct rk312x_codec_priv {
	struct snd_soc_component *component;
	int playback_active, capture_active, rk312x_for_mid, is_rk3128, codec_hp_det, gpio_debug;
	int spk_ctl_gpio, hp_ctl_gpio, mute_delayed_work, hpdet_work;
	int playback_path, capture_path;
	bool capture_fault, playback_fault;
} mid = { .rk312x_for_mid = 1 }, *rk312x_priv = &mid;
static int capture_delayed_work, rk312x_codec_work_capture_type;
static int controls_result, reset_value, writes;
static const unsigned int rk312x_reg_defaults[] = {3};
#define RK312x_RESET 0
#define RK312x_SELECT_CURRENT 0xbc
#define MIC_OFF 0
#define OFF 0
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
#define rk312x_codec_power_down(...) write_codec(0, 0)

static int init_writes, fail_at;

static void queue_pending_work(void)
{
	assert(mid.component && init_writes == 4);
	assert(!mid.capture_fault && mid.capture_path == MIC_OFF);
	assert(!mid.playback_fault && mid.playback_path == OFF);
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
	writes++;
	return 0;
}

#include "callbacks.inc"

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
	init_writes = 0;
	assert(!rk312x_probe(&component));
	queue_pending_work();
	assert(!rk312x_suspend(&component));
	assert(writes == 4 && init_writes == 4);
	rk312x_remove(&component);
	assert(!mid.component && writes == 6);

	init_writes = 0;
	assert(!rk312x_probe(&component));
	queue_pending_work();
	rk312x_remove(&component);
	assert(!mid.component && init_writes == 4 && writes == 8);
	rk312x_platform_shutdown(NULL);
	assert(writes == 8);

	init_writes = 0;
	assert(!rk312x_probe(&component));
	queue_pending_work();
	rk312x_platform_shutdown(NULL);
	assert(init_writes == 4 && writes == 10);
	return 0;
}
