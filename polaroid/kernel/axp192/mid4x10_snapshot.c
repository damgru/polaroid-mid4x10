// SPDX-License-Identifier: GPL-2.0-only
/* Diagnostic DT only. Do not bind the MFD, claim an IRQ or install poweroff. */
#include <linux/i2c.h>
#include <linux/mfd/axp20x.h>
#include <linux/module.h>
#include <linux/of.h>

static bool camera;
module_param(camera, bool, 0400);
MODULE_PARM_DESC(camera, "Sample camera GPIO1/2 instead of radio GPIO3/4");

static ssize_t snapshot_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	const u8 *sample = dev_get_drvdata(dev);

	if (camera)
		return sysfs_emit(buf, "MIDB147PCE51: AXP192 REG92=%02x REG93=%02x REG94=%02x\n",
				  sample[0], sample[1], sample[2]);
	return sysfs_emit(buf, "MIDB147PCE51: AXP192 REG95=%02x REG96=%02x\n",
			  sample[0], sample[1]);
}
static DEVICE_ATTR_RO(snapshot);

static struct attribute *snapshot_attrs[] = {
	&dev_attr_snapshot.attr,
	NULL,
};
ATTRIBUTE_GROUPS(snapshot);

static int snapshot_probe(struct i2c_client *client)
{
	struct device *dev = &client->dev;
	u8 *sample;
	static const u8 radio_regs[] = { AXP192_GPIO4_3_CTRL, AXP192_GPIO4_3_STATE };
	static const u8 camera_regs[] = {
		AXP192_GPIO1_CTRL, AXP192_GPIO2_CTRL, AXP192_GPIO2_0_STATE,
	};
	const u8 *regs = camera ? camera_regs : radio_regs;
	size_t count = camera ? ARRAY_SIZE(camera_regs) : ARRAY_SIZE(radio_regs);

	if (client->addr != 0x34 || client->flags & I2C_CLIENT_TEN ||
	    !of_device_is_compatible(dev->of_node, "polaroid,mid4x10-axp192-snapshot") ||
	    of_device_is_compatible(dev->of_node, "x-powers,axp192"))
		return -ENODEV;

	sample = devm_kmalloc(dev, count, GFP_KERNEL);
	if (!sample)
		return -ENOMEM;
	for (size_t i = 0; i < count; ++i) {
		int value = i2c_smbus_read_byte_data(client, regs[i]);

		if (value < 0)
			return dev_err_probe(dev, value, "AXP192 %s read failed\n",
					     i + 1 == count ? "state" : "mode");
		sample[i] = value;
	}
	i2c_set_clientdata(client, sample);
	if (camera)
		dev_notice(dev, "AXP192 snapshot REG92=%02x REG93=%02x REG94=%02x\n",
			   sample[0], sample[1], sample[2]);
	else
		dev_notice(dev, "AXP192 snapshot REG95=%02x REG96=%02x\n",
			   sample[0], sample[1]);
	return 0;
}

static const struct of_device_id snapshot_ids[] = {
	{ .compatible = "polaroid,mid4x10-axp192-snapshot" },
	{ }
};
MODULE_DEVICE_TABLE(of, snapshot_ids);

static struct i2c_driver snapshot_driver = {
	.driver = {
		.name = "mid4x10-snapshot",
		.dev_groups = snapshot_groups,
		.of_match_table = snapshot_ids,
	},
	.probe = snapshot_probe,
};
module_i2c_driver(snapshot_driver);
MODULE_DESCRIPTION("Read MID4X10 radio or camera pin configuration before AXP192 MFD setup");
MODULE_LICENSE("GPL");
