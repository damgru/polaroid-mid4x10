// SPDX-License-Identifier: GPL-2.0-only
// Compile the actual MID callbacks with simulated register writes.
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include "rk312x_codec.h"

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define DBG(...)
#define usleep_range(...) assert(0)
#define snd_soc_component_update_bits(...) assert(0)
#define rk312x_reset(...) assert(0)

struct snd_soc_component { int dummy; } component;
struct snd_kcontrol;
struct snd_ctl_elem_value {
	struct { struct { unsigned int item[1]; } enumerated; } value;
};
static struct rk312x_codec_priv {
	struct snd_soc_component *component;
	int rk312x_for_mid, capture_volume;
	long capture_path;
	bool capture_fault;
} mid = { .component = &component, .rk312x_for_mid = 1, .capture_volume = 17 },
  *rk312x_priv = &mid;
static int writes, fail_at, fail_again;
static unsigned int registers[0x168 / 4];

static int snd_soc_component_write(struct snd_soc_component *c, unsigned int reg,
				   unsigned int value)
{
	assert(c == &component);
	assert(reg % 4 == 0 && reg / 4 < ARRAY_SIZE(registers));
	/* Reject any write outside the ADC, ALC and capture gain registers. */
	assert(reg == 0x28 || (reg >= 0x88 && reg <= 0x9c) ||
	       reg == 0x10c || reg == 0x14c);
	writes++;
	if (writes == fail_at)
		return -EIO;
	if (writes == fail_again)
		return -ETIMEDOUT;
	registers[reg / 4] = value;
	return 0;
}

#include "capture.inc"

static int select_path(unsigned int path, int first, int second)
{
	struct snd_ctl_elem_value ctl = {0};

	ctl.value.enumerated.item[0] = path;
	writes = 0;
	fail_at = first;
	fail_again = second;
	return rk312x_capture_path_put(NULL, &ctl);
}

static int read_path(void)
{
	struct snd_ctl_elem_value ctl = {0};
	int ret = rk312x_capture_path_get(NULL, &ctl);

	if (ret < 0)
		return ret;
	return ctl.value.enumerated.item[0];
}

int main(void)
{
	const int up = RK312x_CODEC_CAPTURE_POWER_UP_LIST_LEN + 2;
	const int down = RK312x_CODEC_CAPTURE_POWER_DOWN_LIST_LEN;

	assert(up == 22 && down == 16);
	assert(select_path(BT_Sco_Mic + 1, 0, 0) == -EINVAL && !writes);
	assert(select_path(Main_Mic, 0, 0) == 1 && writes == up);
	assert(registers[0x10c / 4] == 0x31 && registers[0x14c / 4] == 0x31);
	assert(select_path(Main_Mic, 0, 0) == 0 && !writes);
	assert(select_path(Hands_Free_Mic, 0, 0) == 1 && !writes);
	assert(select_path(BT_Sco_Mic, 0, 0) == 1 && writes == down);
	assert(select_path(Main_Mic, 0, 0) == 1 && writes == up);
	assert(select_path(MIC_OFF, 0, 0) == 1 && writes == down);
	for (int i = 1; i <= up; ++i) {
		assert(select_path(Main_Mic, i, 0) == -EIO && writes == i + down);
		assert(read_path() == MIC_OFF);
		assert(registers[0x88 / 4] == 0 && registers[0x9c / 4] == 0);
	}
	for (int i = 1; i <= down; ++i) {
		assert(select_path(Main_Mic, 0, 0) == 1);
		assert(select_path(MIC_OFF, i, 0) == -EIO && writes == down);
		assert(read_path() == -EIO);
		assert(select_path(Main_Mic, 0, 0) == -EIO && !writes);
		assert(select_path(MIC_OFF, 0, 0) == 1 && writes == down);
		assert(read_path() == MIC_OFF);
		/* Preserve the first failure if rollback itself also fails. */
		assert(select_path(Main_Mic, up, up + i) == -EIO && writes == up + down);
		assert(read_path() == -EIO);
		assert(select_path(MIC_OFF, 0, 0) == 1 && writes == down);
		assert(read_path() == MIC_OFF);
	}
	mid.component = NULL;
	assert(select_path(Main_Mic, 0, 0) == -ENODEV && !writes);
	assert(read_path() == -ENODEV);
	return 0;
}
