// SPDX-License-Identifier: GPL-2.0-only
#include <linux/platform_device.h>

#include "pmic.h"
#include "power.h"

static int monitor_probe(struct platform_device *pdev)
{
	struct regmap *map = mid4x10_pmic(&pdev->dev);

	if (IS_ERR(map))
		return PTR_ERR(map);
	return monitor_register(&pdev->dev, map);
}

static const struct of_device_id monitor_ids[] = {
	{ .compatible = "polaroid,mid4x10-power" },
	{ }
};
MODULE_DEVICE_TABLE(of, monitor_ids);

static struct platform_driver monitor_driver = {
	.probe = monitor_probe,
	.driver = {
		.name = "mid4x10-power",
		.of_match_table = monitor_ids,
	},
};
module_platform_driver(monitor_driver);
MODULE_DESCRIPTION("Read-only Polaroid AXP192 battery and input monitor");
MODULE_LICENSE("GPL");
