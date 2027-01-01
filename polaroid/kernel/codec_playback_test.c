// SPDX-License-Identifier: GPL-2.0-only
// Compile the actual MID callbacks with simulated DAC writes.
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include "rk312x_codec.h"

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define DBG(...)
#define usleep_range(lo, hi) assert((lo) == 1000 && (hi) == 1100)
#define snd_soc_component_update_bits(...) assert(0)
#define rk312x_reset(...) assert(0)

struct snd_soc_component { int dummy; } component;
struct snd_kcontrol;
struct snd_ctl_elem_value {
	struct { struct { unsigned int item[1]; } enumerated; } value;
};
static struct rk312x_codec_priv {
	struct snd_soc_component *component;
	int rk312x_for_mid;
	unsigned int spk_volume, hp_volume;
	long playback_path;
	bool playback_fault;
} mid = { .component = &component, .rk312x_for_mid = 1, .spk_volume = 25, .hp_volume = 11 },
  *rk312x_priv = &mid;
static int writes, fail_at, fail_again;
static unsigned int registers[0xbc / 4];

static int snd_soc_component_write(struct snd_soc_component *c, unsigned int reg,
				   unsigned int value)
{
	assert(c == &component);
	assert(reg % 4 == 0 && reg / 4 < ARRAY_SIZE(registers));
	assert(reg == 0x18 || (reg >= 0xa0 && reg <= 0xb8));
	writes++;
	if (writes == fail_at)
		return -EIO;
	if (writes == fail_again)
		return -ETIMEDOUT;
	registers[reg / 4] = value;
	return 0;
}

#include "playback.inc"

static int select_path(unsigned int path, int first, int second)
{
	struct snd_ctl_elem_value ctl = {0};

	ctl.value.enumerated.item[0] = path;
	writes = 0;
	fail_at = first;
	fail_again = second;
	return rk312x_playback_path_put(NULL, &ctl);
}

static int read_path(void)
{
	struct snd_ctl_elem_value ctl = {0};
	int ret = rk312x_playback_path_get(NULL, &ctl);

	if (ret < 0)
		return ret;
	return ctl.value.enumerated.item[0];
}

static void check_gain(unsigned int gain)
{
	assert(registers[0xb4 / 4] == gain && registers[0xb8 / 4] == gain);
}

static void recover(int down)
{
	assert(read_path() == -EIO);
	assert(select_path(SPK_PATH, 0, 0) == -EIO && !writes);
	assert(select_path(BT, 0, 0) == -EIO && !writes);
	assert(select_path(OFF, 0, 0) == 1 && writes == down);
	assert(read_path() == OFF);
	check_gain(0);
}

int main(void)
{
	const int up = RK312x_CODEC_PLAYBACK_POWER_UP_LIST_LEN + 2;
	const int down = RK312x_CODEC_PLAYBACK_POWER_DOWN_LIST_LEN;
	const unsigned int hp[] = {HP_NO_MIC, HP_PATH, RING_HP, RING_HP_NO_MIC};
	const unsigned int spk[] = {SPK_PATH, RING_SPK, SPK_HP, RING_SPK_HP};

	assert(up == 22 && down == 13);
	assert(select_path(RING_SPK_HP + 1, 0, 0) == -EINVAL && !writes);
	assert(select_path(RCV, 0, 0) == 1 && !writes);
	assert(select_path(BT, 0, 0) == 1 && !writes);
	for (size_t i = 0; i < ARRAY_SIZE(spk); i++) {
		assert(select_path(spk[i], 0, 0) == 1 && writes == up);
		assert(select_path(spk[i], 0, 0) == 0 && !writes);
		assert(select_path(~0u, 0, 0) == -EINVAL && !writes);
		assert(read_path() == spk[i]);
		check_gain(mid.spk_volume);
		assert(select_path(hp[i], 0, 0) == 1 && writes == 2);
		assert(read_path() == hp[i]);
		check_gain(mid.hp_volume);
		assert(select_path(spk[i], 0, 0) == 1 && writes == 2);
		check_gain(mid.spk_volume);
		assert(select_path(i % 2 ? RCV : BT, 0, 0) == 1 && writes == down);
		check_gain(0);
	}
	assert(select_path(OFF, 0, 0) == 1 && !writes);
	for (int i = 1; i <= up; ++i) {
		assert(select_path(SPK_PATH, i, 0) == -EIO && writes == i + down);
		assert(read_path() == OFF);
		check_gain(0);
		assert(registers[0xb0 / 4] == 0 && registers[0xa4 / 4] == 0);
	}
	for (int i = 1; i <= down; ++i) {
		assert(select_path(HP_NO_MIC, 0, 0) == 1 && writes == up);
		assert(select_path(OFF, i, 0) == -EIO && writes == down);
		recover(down);
		/* Preserve the initial failure across rollback errors. */
		assert(select_path(HP_NO_MIC, up, up + i) == -EIO && writes == up + down);
		recover(down);
	}
	for (int i = 1; i <= 2; ++i) {
		assert(select_path(SPK_PATH, 0, 0) == 1);
		assert(select_path(HP_NO_MIC, i, 0) == -EIO && writes == i + down);
		assert(read_path() == OFF);
		check_gain(0);
		assert(select_path(HP_NO_MIC, 0, 0) == 1 && writes == up);
		assert(select_path(SPK_PATH, i, i + 1) == -EIO && writes == i + down);
		recover(down);
	}
	mid.component = NULL;
	assert(select_path(SPK_PATH, 0, 0) == -ENODEV && !writes);
	assert(read_path() == -ENODEV);
	return 0;
}
