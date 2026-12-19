// SPDX-License-Identifier: GPL-2.0-only
#include <linux/platform_device.h>

#include "pmic.h"
#include "radio-gpio.h"

static int mid4x10_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct regmap *map = mid4x10_pmic(dev);
	struct gpio_chip *gc;
	int ret;

	if (IS_ERR(map))
		return PTR_ERR(map);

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
