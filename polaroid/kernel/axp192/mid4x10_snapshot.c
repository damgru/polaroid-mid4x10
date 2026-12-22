// SPDX-License-Identifier: GPL-2.0-only
/* Diagnostic DT only. Do not bind the MFD, claim an IRQ or install poweroff. */
#include <linux/i2c.h>
#include <linux/mfd/axp20x.h>
#include <linux/module.h>
#include <linux/of.h>

static int snapshot_probe(struct i2c_client *client)
{
	struct device *dev = &client->dev;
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
		.of_match_table = snapshot_ids,
	},
	.probe = snapshot_probe,
};
module_i2c_driver(snapshot_driver);
MODULE_DESCRIPTION("Read MID4X10 radio pin configuration before AXP192 MFD setup");
MODULE_LICENSE("GPL");
