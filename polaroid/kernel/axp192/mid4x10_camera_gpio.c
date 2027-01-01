// SPDX-License-Identifier: GPL-2.0-only
#include <linux/platform_device.h>

#include "pmic.h"
#include "camera-gpio.h"

static int camera_gpio_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct regmap *map = mid4x10_pmic(dev);
	struct camera_gpio *cam;
	int ret;

	if (IS_ERR(map))
		return PTR_ERR(map);
	cam = devm_kzalloc(dev, sizeof(*cam), GFP_KERNEL);
	if (!cam)
		return -ENOMEM;
	ret = camera_gpio_setup(cam, dev, map);
	if (ret)
		return dev_err_probe(dev, ret, "AXP192 camera lines unavailable\n");
	return devm_gpiochip_add_data(dev, &cam->chip, cam);
}

static const struct of_device_id camera_gpio_ids[] = {
	{ .compatible = "polaroid,mid4x10-camera-gpio" },
	{ }
};
MODULE_DEVICE_TABLE(of, camera_gpio_ids);

static struct platform_driver camera_gpio_driver = {
	.probe = camera_gpio_probe,
	.driver = {
		.name = "mid4x10-camera-gpio",
		.of_match_table = camera_gpio_ids,
	},
};
module_platform_driver(camera_gpio_driver);
MODULE_DESCRIPTION("Polaroid MID4X10 AXP192 camera powerdown outputs");
MODULE_LICENSE("GPL");
