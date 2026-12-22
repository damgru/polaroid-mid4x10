// SPDX-License-Identifier: GPL-2.0-only
/* QEMU regression module. Never look up or access a physical I2C device. */
#include <linux/gpio/consumer.h>
#include <linux/gpio/machine.h>
#include <linux/platform_device.h>

#include "radio-gpio.h"

struct fake_pmic {
	unsigned int mode;
	unsigned int state;
	unsigned int writes;
	unsigned int fail_read;
	unsigned int fail_read_once;
	bool fail_write;
	unsigned int dropped_writes;
	bool fail_readback;
	bool persistent_readback;
	bool toggle_wlan;
	int first_error;
	bool lost_ack;
	bool change_mode;
	bool change_bt;
};

static int fake_read(void *ctx, unsigned int reg, unsigned int *val)
{
	struct fake_pmic *pmic = ctx;

	if (reg == pmic->fail_read_once) {
		pmic->fail_read_once = 0;
		return -EIO;
	}
	if (reg == pmic->fail_read)
		return -EIO;
	if (reg == AXP192_GPIO4_3_CTRL)
		*val = pmic->mode;
	else if (reg == AXP192_GPIO4_3_STATE)
		*val = pmic->state;
	else
		return -EINVAL;
	return 0;
}

static int fake_write(void *ctx, unsigned int reg, unsigned int val)
{
	struct fake_pmic *pmic = ctx;

	pmic->writes++;
	if (reg != AXP192_GPIO4_3_STATE)
		return -EINVAL;
	if (pmic->writes == 1 && pmic->first_error) {
		if (pmic->lost_ack)
			pmic->state = val;
		if (pmic->change_mode)
			pmic->mode = 0;
		if (pmic->change_bt)
			pmic->state ^= BIT(1);
		return pmic->first_error;
	}
	if (pmic->fail_write)
		return -EIO;
	if (pmic->writes <= pmic->dropped_writes) {
		if (pmic->change_bt)
			pmic->state ^= BIT(1);
		return 0;
	}
	pmic->state = val;
	if (pmic->fail_readback)
		pmic->fail_read_once = AXP192_GPIO4_3_STATE;
	if (pmic->persistent_readback)
		pmic->fail_read = AXP192_GPIO4_3_STATE;
	if (pmic->toggle_wlan)
		pmic->state ^= BIT(0);
	return 0;
}

static bool fake_volatile(struct device *dev, unsigned int reg)
{
	return reg == AXP192_GPIO4_3_STATE;
}

static const struct regmap_config fake_config = {
	.reg_bits = 8,
	.val_bits = 8,
	.max_register = AXP192_GPIO4_3_STATE,
	.reg_read = fake_read,
	.reg_write = fake_write,
	.volatile_reg = fake_volatile,
	.cache_type = REGCACHE_MAPLE,
};

static int exercise(struct fake_pmic *pmic, struct gpio_desc *wlan, struct gpio_desc *bt)
{
	unsigned int mode, state;

	/* Wi-Fi reset asserted low, Bluetooth enable asserted high. */
	for (state = 0; state < 256; state++) {
		pmic->state = state;
		if (gpiod_set_value_cansleep(wlan, 1) || pmic->state != (state & ~1U))
			return -EINVAL;
		if (gpiod_set_value_cansleep(bt, 1) || pmic->state != ((state & ~1U) | 2))
			return -EINVAL;
		if (gpiod_set_value_cansleep(wlan, 0) || pmic->state != (state | 3))
			return -EINVAL;
		if (gpiod_set_value_cansleep(bt, 0) || pmic->state != ((state | 1) & ~2U))
			return -EINVAL;
		if (gpiod_get_value_cansleep(wlan) || gpiod_get_value_cansleep(bt))
			return -EINVAL;
	}

	for (mode = 0; mode < 256; mode++) {
		if ((mode & 0x8f) == 0x85)
			continue;
		pmic->mode = mode;
		pmic->writes = 0;
		if (gpiod_set_value_cansleep(bt, 1) != -EPERM || pmic->writes)
			return -EINVAL;
	}
	pmic->mode = 0x85;
	pmic->fail_read = AXP192_GPIO4_3_CTRL;
	if (gpiod_set_value_cansleep(bt, 1) != -EIO || pmic->writes)
		return -EINVAL;
	pmic->fail_read = AXP192_GPIO4_3_STATE;
	if (gpiod_set_value_cansleep(bt, 1) != -EIO || pmic->writes)
		return -EINVAL;
	pmic->fail_read = 0;
	pmic->fail_write = true;
	if (gpiod_set_value_cansleep(bt, 1) != -EIO || pmic->writes != 1)
		return -EINVAL;

	/* H5 suspend: a failed BT shutdown must leave WLAN untouched.
	 * Retry through the GPIO consumer API after the I2C error clears.
	 */
	for (state = 3; state < 256; state += 4) {
		pmic->state = state;
		pmic->writes = 0;
		pmic->fail_write = true;
		if (gpiod_set_value_cansleep(bt, 0) != -EIO ||
		    pmic->writes != 1 || pmic->state != state)
			return -EINVAL;
		pmic->fail_write = false;
		if (gpiod_set_value_cansleep(bt, 0) ||
		    pmic->writes != 2 || pmic->state != (state & ~2U))
			return -EINVAL;
	}
	return 0;
}

/* H5 must see failures without the provider repeating a Bluetooth pulse. */
static int bt_readback(struct fake_pmic *pmic, struct gpio_desc *bt)
{
	unsigned int state, target;

	for (state = 0; state < 256; state++) {
		target = !(state & BIT(1));
		*pmic = (struct fake_pmic) {
			.mode = 0x85, .state = state, .dropped_writes = 1,
		};
		if (gpiod_set_value_cansleep(bt, target) != -EIO ||
		    pmic->writes != 1 || pmic->state != state)
			return -EINVAL;

		*pmic = (struct fake_pmic) {
			.mode = 0x85, .state = state, .fail_readback = true,
			.toggle_wlan = true,
		};
		if (gpiod_set_value_cansleep(bt, target) ||
		    pmic->fail_read_once || pmic->writes != 1 ||
		    pmic->state != (state ^ BIT(1) ^ BIT(0)))
			return -EINVAL;

		*pmic = (struct fake_pmic) {
			.mode = 0x85, .state = state, .persistent_readback = true,
		};
		if (gpiod_set_value_cansleep(bt, target) != -EIO ||
		    pmic->writes != 1 || pmic->state != (state ^ BIT(1)))
			return -EINVAL;
	}
	return 0;
}

/* Use the same GPIO array API as mmc-pwrseq-simple. */
static int wlan_recovery(struct fake_pmic *pmic, struct gpio_desc *wlan)
{
	static const int errors[] = { -EIO, -EREMOTEIO, -ETIMEDOUT };
	static const unsigned int regs[] = { AXP192_GPIO4_3_CTRL, AXP192_GPIO4_3_STATE };
	unsigned int i, reset;
	unsigned long bits;

	for (i = 0; i < ARRAY_SIZE(regs); i++) {
		*pmic = (struct fake_pmic) {
			.mode = 0x85, .state = 2, .fail_read_once = regs[i],
		};
		bits = 0;
		if (gpiod_set_array_value_cansleep(1, &wlan, NULL, &bits) ||
		    pmic->fail_read_once || pmic->writes != 1 || pmic->state != 3)
			return -EINVAL;
	}

	for (reset = 0; reset < 2; reset++) {
		for (i = 0; i < ARRAY_SIZE(errors); i++) {
			*pmic = (struct fake_pmic) {
				.mode = 0x85, .state = 0xa2 | reset,
				.first_error = errors[i], .change_bt = true,
			};
			bits = reset;
			if (gpiod_set_array_value_cansleep(1, &wlan, NULL, &bits) ||
			    pmic->writes != 2 || pmic->state != (0xa0 | !reset))
				return -EINVAL;
		}

		/* An acknowledged write can leave the WLAN latch unchanged. */
		*pmic = (struct fake_pmic) {
			.mode = 0x85, .state = 0xa2 | reset,
			.dropped_writes = 1, .change_bt = true,
		};
		bits = reset;
		if (gpiod_set_array_value_cansleep(1, &wlan, NULL, &bits) ||
		    pmic->writes != 2 || pmic->state != (0xa0 | !reset))
			return -EINVAL;

		*pmic = (struct fake_pmic) {
			.mode = 0x85, .state = 0xa2 | reset, .dropped_writes = 2,
		};
		bits = reset;
		if (gpiod_set_array_value_cansleep(1, &wlan, NULL, &bits) != -EIO ||
		    pmic->writes != 2 || pmic->state != (0xa2 | reset))
			return -EINVAL;

		/* A failed readback must not force a second, redundant write. */
		*pmic = (struct fake_pmic) {
			.mode = 0x85, .state = 0xa2 | reset, .fail_readback = true,
		};
		bits = reset;
		if (gpiod_set_array_value_cansleep(1, &wlan, NULL, &bits) ||
		    pmic->fail_read_once || pmic->writes != 1 || pmic->state != (0xa2 | !reset))
			return -EINVAL;

		/* The first write reached the chip despite the lost ACK. */
		*pmic = (struct fake_pmic) {
			.mode = 0x85, .state = 0xa2 | reset,
			.first_error = -EIO, .lost_ack = true,
		};
		bits = reset;
		if (gpiod_set_array_value_cansleep(1, &wlan, NULL, &bits) ||
		    pmic->writes != 1 || pmic->state != (0xa2 | !reset))
			return -EINVAL;
	}

	*pmic = (struct fake_pmic) {
		.mode = 0x85, .state = 2, .first_error = -EIO, .change_mode = true,
	};
	bits = 0;
	if (gpiod_set_array_value_cansleep(1, &wlan, NULL, &bits) != -EPERM ||
	    pmic->writes != 1 || pmic->state != 2)
		return -EINVAL;
	*pmic = (struct fake_pmic) { .mode = 0x85, .state = 2, .fail_write = true };
	bits = 0;
	if (gpiod_set_array_value_cansleep(1, &wlan, NULL, &bits) != -EIO ||
	    pmic->writes != 2 || pmic->state != 2)
		return -EINVAL;
	return 0;
}

static int __init test_init(void)
{
	struct fake_pmic pmic = { .mode = 0x85 };
	struct platform_device *pdev;
	struct gpio_chip gc = {};
	struct gpio_desc *wlan, *bt;
	struct regmap *map;
	unsigned int val;
	int ret;

	pdev = platform_device_register_simple("mid4x10-gpio-test", -1, NULL, 0);
	if (IS_ERR(pdev))
		return PTR_ERR(pdev);
	map = regmap_init(&pdev->dev, NULL, &pmic, &fake_config);
	if (IS_ERR(map)) {
		ret = PTR_ERR(map);
		goto out;
	}
	/* Prime the cache with a valid mode and then switch to charger mode. */
	ret = regmap_read(map, AXP192_GPIO4_3_CTRL, &val);
	if (ret)
		goto release_map;
	pmic.mode = 0;
	if (radio_setup(&gc, &pdev->dev, map) != -EPERM || pmic.writes) {
		ret = -EINVAL;
		goto release_map;
	}
	pmic.mode = 0x85;
	ret = radio_setup(&gc, &pdev->dev, map);
	if (ret)
		goto release_map;
	ret = gpiochip_add_data(&gc, map);
	if (ret)
		goto release_map;
	wlan = gpiochip_request_own_desc(&gc, 0, "wlan", GPIO_ACTIVE_LOW, GPIOD_OUT_HIGH);
	if (IS_ERR(wlan)) {
		ret = PTR_ERR(wlan);
		goto remove_chip;
	}
	bt = gpiochip_request_own_desc(&gc, 1, "bt", GPIO_ACTIVE_HIGH, GPIOD_OUT_LOW);
	if (IS_ERR(bt)) {
		ret = PTR_ERR(bt);
		goto free_wlan;
	}
	ret = exercise(&pmic, wlan, bt);
	if (!ret) {
		ret = bt_readback(&pmic, bt);
		if (ret)
			pr_err("MID4X10: Bluetooth GPIO readback failed\n");
	}
	if (!ret) {
		ret = wlan_recovery(&pmic, wlan);
		if (ret)
			pr_err("MID4X10: WLAN GPIO recovery failed\n");
	}
	gpiochip_free_own_desc(bt);
free_wlan:
	gpiochip_free_own_desc(wlan);
remove_chip:
	gpiochip_remove(&gc);
release_map:
	regmap_exit(map);
out:
	platform_device_unregister(pdev);
	if (!ret)
		pr_info("MID4X10: simulated AXP192 GPIO tests passed\n");
	return ret;
}
module_init(test_init);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("MID4X10 simulated radio GPIO tests");
