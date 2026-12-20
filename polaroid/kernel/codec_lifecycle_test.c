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
	int spk_ctl_gpio, hp_ctl_gpio, init_delayed_work, mute_delayed_work, hpdet_work;
} mid = { .rk312x_for_mid = 1 }, *rk312x_priv = &mid;
static int capture_delayed_work, rk312x_codec_work_capture_type;
static int controls_result, reset_value, writes;
static const unsigned int rk312x_reg_defaults[] = {3};
#define RK312x_RESET 0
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
#define schedule_delayed_work(work, delay) (*(work) = (delay))
#define cancel_delayed_work_sync(work) (*(work) = 0)
#define gpiod_set_value(...) assert(0)
#define regmap_read(...) assert(0)
#define regmap_write(...) write_codec()
#define snd_soc_component_write(...) write_codec()
#define rk312x_codec_power_down(...) write_codec()

static void queue_pending_work(void)
{
	assert(mid.init_delayed_work == 3000);
	mid.mute_delayed_work = mid.hpdet_work = capture_delayed_work = 1;
	rk312x_codec_work_capture_type = 1;
}

static void write_codec(void)
{
	assert(mid.component && !mid.init_delayed_work);
	assert(!mid.mute_delayed_work && !mid.hpdet_work && !capture_delayed_work);
	assert(rk312x_codec_work_capture_type == RK312x_CODEC_WORK_NULL);
	writes++;
}

#include "callbacks.inc"

int main(void)
{
	struct snd_soc_component component = {0};

	assert(rk312x_probe(&component) == -ENODEV);
	assert(!mid.component && !mid.init_delayed_work);
	reset_value = 3;
	controls_result = -ENOMEM;
	assert(rk312x_probe(&component) == -ENOMEM);
	assert(!mid.component && !mid.init_delayed_work);
	rk312x_platform_shutdown(NULL);
	assert(!writes);

	controls_result = 0;
	int *unsupported[] = {&mid.gpio_debug, &mid.codec_hp_det, &mid.is_rk3128,
			      &mid.rk312x_for_mid};
	for (size_t i = 0; i < sizeof(unsupported) / sizeof(*unsupported); i++) {
		*unsupported[i] ^= 1;
		assert(rk312x_probe(&component) == -EINVAL);
		assert(!mid.component && !mid.init_delayed_work);
		*unsupported[i] ^= 1;
	}

	assert(!rk312x_probe(&component));
	queue_pending_work();
	assert(!rk312x_suspend(&component));
	assert(writes == 4 && !mid.init_delayed_work);
	rk312x_remove(&component);
	assert(!mid.component && writes == 6);

	assert(!rk312x_probe(&component));
	queue_pending_work();
	rk312x_remove(&component);
	assert(!mid.component && !mid.init_delayed_work && writes == 8);
	rk312x_platform_shutdown(NULL);
	assert(writes == 8);

	assert(!rk312x_probe(&component));
	queue_pending_work();
	rk312x_platform_shutdown(NULL);
	assert(!mid.init_delayed_work && writes == 10);
	return 0;
}
