// SPDX-License-Identifier: GPL-2.0-only
#include <linux/i2c.h>
#include <linux/of.h>
#include <linux/platform_device.h>

#include "radio-gpio.h"

static int mid4x10_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct device_node *node;
	struct i2c_client *pmic;
	struct gpio_chip *gc;
	struct regmap *map;
	int ret;

	node = of_parse_phandle(dev->of_node, "pmic", 0);
	if (!node || !of_device_is_compatible(node, "x-powers,axp192")) {
		of_node_put(node);
		return -EINVAL;
	}
	pmic = of_find_i2c_device_by_node(node);
	of_node_put(node);
	if (!pmic)
		return -EPROBE_DEFER;

	/* Reuse the MFD driver's regmap and follow its lifetime. */
	if (pmic->addr != 0x34) {
		put_device(&pmic->dev);
		return -ENODEV;
	}
	if (!device_link_add(dev, &pmic->dev, DL_FLAG_AUTOREMOVE_CONSUMER)) {
		put_device(&pmic->dev);
		return -EINVAL;
	}
	map = NULL;
	if (device_trylock(&pmic->dev)) {
		if (device_is_bound(&pmic->dev))
			map = dev_get_regmap(&pmic->dev, NULL);
		device_unlock(&pmic->dev);
	}
	put_device(&pmic->dev);
	if (!map)
		return -EPROBE_DEFER;

	gc = devm_kzalloc(dev, sizeof(*gc), GFP_KERNEL);
	if (!gc)
		return -ENOMEM;
	ret = radio_setup(gc, dev, map);
	if (ret)
		return dev_err_probe(dev, ret, "AXP192 radio outputs unavailable\n");
	return devm_gpiochip_add_data(dev, gc, map);
}

static const struct of_device_id mid4x10_ids[] = {
	{ .compatible = "polaroid,mid4x10-radio-gpio" },
	{ }
};
MODULE_DEVICE_TABLE(of, mid4x10_ids);

static struct platform_driver mid4x10_driver = {
	.probe = mid4x10_probe,
	.driver = {
		.name = "mid4x10-radio-gpio",
		.of_match_table = mid4x10_ids,
	},
};
module_platform_driver(mid4x10_driver);
MODULE_DESCRIPTION("Polaroid MID4X10 AXP192 radio outputs");
MODULE_LICENSE("GPL");
