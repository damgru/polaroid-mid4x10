// SPDX-License-Identifier: GPL-2.0-only
/* Diagnostic DT only. Do not bind the MFD, claim an IRQ or install poweroff. */
#include <linux/i2c.h>
#include <linux/mfd/axp20x.h>
#include <linux/module.h>
#include <linux/of.h>

static ssize_t snapshot_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	const u8 *sample = dev_get_drvdata(dev);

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
	int mode, state;

	if (client->addr != 0x34 || client->flags & I2C_CLIENT_TEN ||
	    !of_device_is_compatible(dev->of_node, "polaroid,mid4x10-axp192-snapshot") ||
	    of_device_is_compatible(dev->of_node, "x-powers,axp192"))
		return -ENODEV;

	mode = i2c_smbus_read_byte_data(client, AXP192_GPIO4_3_CTRL);
	if (mode < 0)
		return dev_err_probe(dev, mode, "AXP192 mode read failed\n");
	state = i2c_smbus_read_byte_data(client, AXP192_GPIO4_3_STATE);
	if (state < 0)
		return dev_err_probe(dev, state, "AXP192 state read failed\n");

	sample = devm_kmalloc(dev, 2, GFP_KERNEL);
	if (!sample)
		return -ENOMEM;
	sample[0] = mode;
	sample[1] = state;
	i2c_set_clientdata(client, sample);
	dev_notice(dev, "AXP192 snapshot REG95=%02x REG96=%02x\n", mode, state);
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
MODULE_DESCRIPTION("Read MID4X10 radio pin configuration before AXP192 MFD setup");
MODULE_LICENSE("GPL");
