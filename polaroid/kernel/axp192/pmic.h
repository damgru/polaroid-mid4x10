// SPDX-License-Identifier: GPL-2.0-only
#include <linux/i2c.h>
#include <linux/of.h>
#include <linux/regmap.h>

static struct regmap *mid4x10_pmic(struct device *dev)
{
	struct device_node *node;
	struct i2c_client *pmic;
	struct regmap *map;

	node = of_parse_phandle(dev->of_node, "pmic", 0);
	if (!node || !of_device_is_compatible(node, "x-powers,axp192")) {
		of_node_put(node);
		return ERR_PTR(-EINVAL);
	}
	pmic = of_find_i2c_device_by_node(node);
	of_node_put(node);
	if (!pmic)
		return ERR_PTR(-EPROBE_DEFER);

	/* Reuse the MFD driver's regmap and follow its lifetime. */
	if (pmic->addr != 0x34) {
		put_device(&pmic->dev);
		return ERR_PTR(-ENODEV);
	}
	if (!device_link_add(dev, &pmic->dev, DL_FLAG_AUTOREMOVE_CONSUMER)) {
		put_device(&pmic->dev);
		return ERR_PTR(-EINVAL);
	}
	map = NULL;
	if (device_trylock(&pmic->dev)) {
		if (device_is_bound(&pmic->dev))
			map = dev_get_regmap(&pmic->dev, NULL);
		device_unlock(&pmic->dev);
	}
	put_device(&pmic->dev);
	if (!map)
		return ERR_PTR(-EPROBE_DEFER);

	return map;
}
