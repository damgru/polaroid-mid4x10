/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef MID4X10_RADIO_GPIO_H
#define MID4X10_RADIO_GPIO_H

#include <linux/delay.h>
#include <linux/gpio/driver.h>
#include <linux/mfd/axp20x.h>
#include <linux/module.h>
#include <linux/regmap.h>

/*
 * GPIO3 and GPIO4 share a function selector with external charger control.
 * Only accept firmware-configured open-drain outputs. Never write REG95H.
 * Read it from the chip on every change, even on a regcache hit.
 */
static int radio_check_mode(struct regmap *map)
{
	unsigned int mode;
	int ret = regmap_read_bypassed(map, AXP192_GPIO4_3_CTRL, &mode);

	if (ret)
		return ret;
	return (mode & 0x8f) == 0x85 ? 0 : -EPERM;
}

static int radio_direction(struct gpio_chip *gc, unsigned int offset)
{
	return GPIO_LINE_DIRECTION_OUT;
}

static int radio_get(struct gpio_chip *gc, unsigned int offset)
{
	unsigned int state;
	int ret = regmap_read(gpiochip_get_data(gc), AXP192_GPIO4_3_STATE, &state);

	if (ret)
		return ret;
	/* Report the open-drain latch, not the physical input level. */
	return !!(state & BIT(offset));
}

static bool radio_transient(int ret)
{
	return ret == -EIO || ret == -EREMOTEIO || ret == -ETIMEDOUT;
}

static int radio_update(struct regmap *map, unsigned int offset, int value)
{
	unsigned int state;
	bool changed;
	int ret = radio_check_mode(map);

	if (ret)
		return ret;
	/* Output latch: 0 sinks current, 1 releases to the board pull-up. */
	ret = regmap_update_bits_check(map, AXP192_GPIO4_3_STATE, BIT(offset),
				       value ? BIT(offset) : 0, &changed);
	if (ret || !changed)
		return ret;

	/* Only check this output. The other radio may change independently. */
	ret = regmap_read(map, AXP192_GPIO4_3_STATE, &state);
	if (offset && radio_transient(ret)) {
		/* H5 owns the reset sequence. Retry the read, never the pulse. */
		usleep_range(1000, 2000);
		ret = regmap_read(map, AXP192_GPIO4_3_STATE, &state);
	}
	if (ret)
		return ret;
	return !!(state & BIT(offset)) == !!value ? 0 : -EIO;
}

static int radio_set(struct gpio_chip *gc, unsigned int offset, int value)
{
	struct regmap *map = gpiochip_get_data(gc);
	int ret = radio_update(map, offset, value);

	/* H5 handles Bluetooth errors itself. MMC power callbacks are void. */
	if (offset || !ret)
		return ret;
	if (radio_transient(ret)) {
		/* Recheck mode and reread the volatile latch. The first write
		 * may have succeeded or the Bluetooth state may have changed.
		 */
		usleep_range(1000, 2000);
		ret = radio_update(map, offset, value);
	}
	if (ret)
		dev_err_ratelimited(gc->parent, "WLAN enable level %d failed: %d\n",
				    value, ret);
	return ret;
}

static int radio_setup(struct gpio_chip *gc, struct device *dev, struct regmap *map)
{
	static const char *const names[] = { "axp192-gpio3-wlan", "axp192-gpio4-bt" };
	int ret = radio_check_mode(map);

	if (ret)
		return ret;
	gc->parent = dev;
	gc->owner = THIS_MODULE;
	gc->label = dev_name(dev);
	gc->base = -1;
	gc->ngpio = ARRAY_SIZE(names);
	gc->names = names;
	gc->can_sleep = true;
	gc->get_direction = radio_direction;
	gc->direction_output = radio_set;
	gc->get = radio_get;
	gc->set = radio_set;
	return 0;
}
#endif
