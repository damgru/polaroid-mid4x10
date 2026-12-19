// SPDX-License-Identifier: GPL-2.0-only
// QEMU only. No physical adapter, GPIO, IRQ line or firmware execution.
#include <linux/i2c.h>
#include <linux/interrupt.h>
#include <linux/irq.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/property.h>

static int irq;
static bool pressed;
static unsigned int records;

static int transfer(struct i2c_adapter *bus, struct i2c_msg *msg, int count)
{
	static const u8 contact[] = { 1, 0, 0, 0, 0xf0, 0, 0x90, 0x11 }; // (400, 240)
	u8 reg;

	if (!msg[0].len || msg[0].addr != 0x40 || msg[0].flags & I2C_M_RD)
		return -EINVAL;
	reg = msg[0].buf[0];
	if (count == 1) {
		if (msg[0].len == 5) {
			unsigned int slot = records % 33;

			if (reg != (slot ? (slot - 1) * 4 : 0xf0))
				return -EINVAL;
			records++;
		} else if (msg[0].len != 2) {
			return -EINVAL;
		}
		return 1;
	}
	if (count != 2 || !(msg[1].flags & I2C_M_RD))
		return -EINVAL;
	memset(msg[1].buf, 0, msg[1].len);
	if (reg == 0xb0 && msg[1].len == 4 && records == 148 * 33)
		memset(msg[1].buf, 0x5a, 4);
	else if (reg == 0x80 && msg[1].len >= sizeof(contact)) {
		if (READ_ONCE(pressed))
			memcpy(msg[1].buf, contact, sizeof(contact));
	} else if (reg != 0xfc || msg[1].len != 4) {
		return -EINVAL;
	}
	return 2;
}

static u32 functionality(struct i2c_adapter *bus)
{
	return I2C_FUNC_I2C | I2C_FUNC_SMBUS_EMUL;
}

static const struct i2c_algorithm algorithm = {
	.xfer = transfer,
	.functionality = functionality,
};

static struct i2c_adapter adapter = {
	.name = "mid4x10 virtual touch",
	.owner = THIS_MODULE,
	.algo = &algorithm,
};

static const struct property_entry props[] = {
	PROPERTY_ENTRY_STRING("firmware-name", "midb147pce51.fw"),
	PROPERTY_ENTRY_U32("touchscreen-size-x", 801),
	PROPERTY_ENTRY_U32("touchscreen-size-y", 481),
	{}
};

static const struct software_node node = { .properties = props };
static struct irq_chip chip = { .name = "mid4x10-test" };

static int trigger(const char *value, const struct kernel_param *param)
{
	bool down;
	int ret;

	if (irq <= 0 || kstrtobool(value, &down))
		return -EINVAL;
	WRITE_ONCE(pressed, down);
	ret = generic_handle_irq_safe(irq);
	synchronize_irq(irq);
	return ret;
}

static const struct kernel_param_ops ops = { .set = trigger };
module_param_cb(contact, &ops, NULL, 0200);

static int __init touch_test_init(void)
{
	struct i2c_board_info info = {
		I2C_BOARD_INFO("gsl1680", 0x40), // simulated model only
		.swnode = &node,
	};
	struct i2c_client *client;
	int ret;

	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;
	irq = irq_alloc_descs(-1, 1, 1, NUMA_NO_NODE);
	if (irq < 0)
		return irq;
	irq_set_chip_and_handler(irq, &chip, handle_simple_irq);
	irq_clear_status_flags(irq, IRQ_NOREQUEST);
	info.irq = irq;
	ret = i2c_add_adapter(&adapter);
	if (ret)
		goto free_irq_desc;
	client = i2c_new_client_device(&adapter, &info);
	if (!IS_ERR(client) && device_is_bound(&client->dev))
		return 0;
	ret = IS_ERR(client) ? PTR_ERR(client) : -ENODEV;
	i2c_del_adapter(&adapter);
free_irq_desc:
	irq_set_chip_and_handler(irq, NULL, NULL);
	irq_free_desc(irq);
	return ret;
}
module_init(touch_test_init);
MODULE_DESCRIPTION("QEMU virtual I2C and IRQ fixture for MID4X10 Silead tests");
MODULE_LICENSE("GPL");
