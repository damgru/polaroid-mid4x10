/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef MID4X10_CAMERA_PMIC_TEST_H
#define MID4X10_CAMERA_PMIC_TEST_H

#include "camera-gpio.h"

struct fake_camera_pmic {
	unsigned int mode[2];
	unsigned int state;
	unsigned int writes;
	unsigned int *front_writes;
	unsigned int fail_read;
	bool fail_write;
	bool drop_write;
};

static int fake_read(void *ctx, unsigned int reg, unsigned int *val)
{
	struct fake_camera_pmic *pmic = ctx;

	if (reg == pmic->fail_read)
		return -EIO;
	switch (reg) {
	case AXP192_GPIO1_CTRL:
		*val = pmic->mode[0];
		break;
	case AXP192_GPIO2_CTRL:
		*val = pmic->mode[1];
		break;
	case AXP192_GPIO2_0_STATE:
		*val = pmic->state;
		break;
	default:
		return -EINVAL;
	}
	return 0;
}

static int fake_write(void *ctx, unsigned int reg, unsigned int val)
{
	struct fake_camera_pmic *pmic = ctx;

	pmic->writes++;
	if (reg != AXP192_GPIO2_0_STATE || ((val ^ pmic->state) & ~GENMASK(2, 1)))
		return -EINVAL;
	if (pmic->fail_write)
		return -EIO;
	if (!pmic->drop_write) {
		if (pmic->front_writes && (pmic->state & BIT(1)) && !(val & BIT(1)))
			*pmic->front_writes = 0;
		pmic->state = val;
	}
	return 0;
}

static bool fake_volatile(struct device *dev, unsigned int reg)
{
	return reg == AXP192_GPIO2_0_STATE;
}

static const struct regmap_config fake_config = {
	.reg_bits = 8,
	.val_bits = 8,
	.max_register = AXP192_GPIO2_0_STATE,
	.reg_read = fake_read,
	.reg_write = fake_write,
	.volatile_reg = fake_volatile,
	.cache_type = REGCACHE_MAPLE,
};

#endif
