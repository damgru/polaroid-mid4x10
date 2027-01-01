/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef MID4X10_CAMERA_GPIO_H
#define MID4X10_CAMERA_GPIO_H

#include <linux/gpio/driver.h>
#include <linux/mfd/axp20x.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/regmap.h>

/* The stock selectors are 1 (front) and 2 (rear). Do not change
 * pin functions or assume the board has populated pull-ups.
 */
#define CAMERA_PWDN_MASK (BIT(1) | BIT(2))

struct camera_gpio {
	struct gpio_chip chip;
	struct regmap *map;
	struct mutex lock;
};

static int camera_latches(struct regmap *map, unsigned int *state)
{
	unsigned int mode;
	int ret;

	for (unsigned int reg = AXP192_GPIO1_CTRL; reg <= AXP192_GPIO2_CTRL; reg++) {
		ret = regmap_read_bypassed(map, reg, &mode);
		if (ret)
			return ret;
		if (mode & GENMASK(2, 0))
			return -EPERM;
	}
	return regmap_read_bypassed(map, AXP192_GPIO2_0_STATE, state);
}

static int camera_direction(struct gpio_chip *gc, unsigned int offset)
{
	return GPIO_LINE_DIRECTION_OUT;
}

static int camera_get(struct gpio_chip *gc, unsigned int offset)
{
	struct camera_gpio *cam = gpiochip_get_data(gc);
	unsigned int state;
	int ret;

	if (offset >= gc->ngpio)
		return -EINVAL;
	guard(mutex)(&cam->lock);
	ret = camera_latches(cam->map, &state);
	return ret ?: !!(state & BIT(offset + 1));
}

static int camera_set(struct gpio_chip *gc, unsigned int offset, int value)
{
	struct camera_gpio *cam = gpiochip_get_data(gc);
	unsigned int state, bit;
	int ret;

	if (offset >= gc->ngpio)
		return -EINVAL;
	bit = BIT(offset + 1);
	/* Both sensors share the parallel data pins. Serialize the peer
	 * check, masked write and confirmation across both GPIO lines.
	 */
	guard(mutex)(&cam->lock);
	ret = camera_latches(cam->map, &state);
	if (ret)
		return ret;
	if (!value && !(state & (CAMERA_PWDN_MASK ^ bit)))
		return -EBUSY;
	if (!!(state & bit) == !!value)
		return 0;

	ret = regmap_update_bits(cam->map, AXP192_GPIO2_0_STATE, bit, value ? bit : 0);
	if (!ret) {
		ret = camera_latches(cam->map, &state);
		if (!ret && (!!(state & bit) != !!value ||
			     (!value && !(state & (CAMERA_PWDN_MASK ^ bit)))))
			ret = -EIO;
	}
	/* A failed write may have reached the PMIC. Only attempt to
	 * release our line again if both modes can still be verified.
	 */
	if (ret && !value && !camera_latches(cam->map, &state) && !(state & bit))
		regmap_update_bits(cam->map, AXP192_GPIO2_0_STATE, bit, bit);
	return ret;
}

static int camera_gpio_setup(struct camera_gpio *cam, struct device *dev, struct regmap *map)
{
	static const char *const names[] = { "front-camera-pwdn", "rear-camera-pwdn" };
	struct gpio_chip *gc = &cam->chip;
	unsigned int state;
	int ret = camera_latches(map, &state);

	if (ret)
		return ret;
	if ((state & CAMERA_PWDN_MASK) != CAMERA_PWDN_MASK)
		return -EBUSY;
	cam->map = map;
	mutex_init(&cam->lock);
	gc->parent = dev;
	gc->owner = THIS_MODULE;
	gc->label = dev_name(dev);
	gc->base = -1;
	gc->ngpio = ARRAY_SIZE(names);
	gc->names = names;
	gc->can_sleep = true;
	gc->get_direction = camera_direction;
	gc->direction_output = camera_set;
	gc->get = camera_get;
	gc->set = camera_set;
	return 0;
}
#endif
