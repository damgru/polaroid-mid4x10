// SPDX-License-Identifier: GPL-2.0-only
/* QEMU only. No physical I2C bus, no firmware access. */
#include <linux/of.h>
#include <linux/platform_device.h>
#include "power.h"

static struct platform_device *pdev;
static unsigned int scenario, writes;
module_param(scenario, uint, 0600);
module_param(writes, uint, 0400);

static int fake_read(void *ctx, unsigned int reg, unsigned int *val)
{
	unsigned int mode = READ_ONCE(scenario);
	unsigned int voltage = mode == 1 ? 3360 : 3752;

	switch (reg) {
	case AXP20X_PWR_INPUT_STATUS:
		*val = mode == 1 ? 0 : mode == 2 ? 0xb0 : 0xf0;
		break;
	case AXP20X_PWR_OP_MODE:
		*val = mode == 3 ? 0 : mode == 1 || mode == 2 ? 0x20 : 0x60;
		break;
	case AXP20X_ADC_EN1:
		*val = mode == 4 ? 0 : 0xc0;
		break;
	case AXP20X_BATT_V_H:
		if (mode == 5)
			return -EIO;
		*val = voltage >> 4;
		break;
	case AXP20X_BATT_V_L:
		*val = 0xf0 | (voltage & 15);
		break;
	case AXP20X_BATT_CHRG_I_H:
		*val = mode == 1 ? 0 : 27;
		break;
	case AXP20X_BATT_CHRG_I_L:
		*val = mode == 1 ? 0 : 0xe4;
		break;
	case AXP20X_BATT_DISCHRG_I_H:
		*val = mode == 1 ? 31 : 0;
		break;
	case AXP20X_BATT_DISCHRG_I_L:
		*val = mode == 1 ? 0xff : 0;
		break;
	default:
		return -EINVAL;
	}
	return 0;
}

static int fake_write(void *ctx, unsigned int reg, unsigned int val)
{
	writes++;
	return -EPERM;
}

static const struct regmap_config config = {
	.reg_bits = 8, .val_bits = 8,
	.reg_read = fake_read, .reg_write = fake_write,
};

static int __init test_init(void)
{
	struct regmap *map;
	int ret, mv;

	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;
	if (capacity_mv(0) || capacity_mv(4500) != 100)
		return -EINVAL;
	for (mv = 1; mv <= 4500; mv++)
		if (capacity_mv(mv) < capacity_mv(mv - 1))
			return -EINVAL;
	pdev = platform_device_register_simple("power-monitor", -1, NULL, 0);
	if (IS_ERR(pdev))
		return PTR_ERR(pdev);
	map = devm_regmap_init(&pdev->dev, NULL, NULL, &config);
	ret = IS_ERR(map) ? PTR_ERR(map) : monitor_register(&pdev->dev, map);
	if (ret)
		platform_device_unregister(pdev);
	return ret;
}

static void __exit test_exit(void)
{
	platform_device_unregister(pdev);
}
module_init(test_init);
module_exit(test_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("MID4X10 simulated AXP192 supplies");
