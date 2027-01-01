// SPDX-License-Identifier: GPL-2.0-only
/* QEMU virt only. Instantiate the actual Linux MFD on an in-memory bus. */
#include <linux/i2c.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/sched.h>

static bool snapshot, fail_state;
static bool cycle;
module_param(cycle, bool, 0400);
static bool discharge;
module_param(discharge, bool, 0400);
static bool adc = true;
module_param(adc, bool, 0600);

/* All enable and pending bits set. Preserve unused bits on mask writes. */
static u8 regs[256] = {
	[0x32] = 0x13,
	[0x40 ... 0x47] = 0xff, [0x4a] = 0xff, [0x4d] = 0xff,
};

static void set_input(bool plugged)
{
	/* 3752 or 3500 steps at 1.1 mV. Each current step is 0.5 mA. */
	regs[0x00] = plugged ? 0xf0 : 0;
	regs[0x01] = plugged ? 0x60 : 0x20;
	regs[0x78] = plugged ? 0xea : 0xda;
	regs[0x79] = plugged ? 8 : 12;
	regs[0x7a] = plugged ? 27 : 0;
	regs[0x7b] = plugged ? 4 : 0;
	regs[0x7c] = plugged ? 0 : 15;
	regs[0x7d] = plugged ? 0 : 22;
}

/* The adapter lock serializes transfers. Change only the emulated inputs.
 * The board driver's normal poll must detect each edge and notify Android.
 */
static void cycle_input(unsigned int reg)
{
	static unsigned long deadline;
	static unsigned int phase;

	if (!phase && reg == 0x7c && current->mm && current->tgid > 1 &&
	    strcmp(current->comm, "ueventd") && strcmp(current->comm, "init")) {
		pr_notice("MID4X10 PMIC cycle reader %d.\n", current->tgid);
		deadline = jiffies + 10 * HZ;
		phase = 1;
	} else if (reg == 0 && (phase == 1 || phase == 2) &&
		   time_after_eq(jiffies, deadline)) {
		set_input(phase == 2);
		pr_notice("MID4X10 PMIC cycle %s.\n", phase == 1 ? "unplug" : "reconnect");
		deadline = jiffies + 15 * HZ;
		phase++;
	}
}

static int test_xfer(struct i2c_adapter *bus, struct i2c_msg *msg, int count)
{
	unsigned int reg;
	u8 value;

	if (count < 1 || msg->addr != 0x34 || msg->flags & I2C_M_RD || !msg->len)
		goto bad;
	reg = msg->buf[0];
	if (count == 2 && msg->len == 1 && msg[1].addr == 0x34 &&
	    msg[1].flags & I2C_M_RD && msg[1].len <= sizeof(regs) - reg) {
		if (cycle)
			cycle_input(reg);
		if (snapshot) {
			pr_notice("MID4X10 snapshot read %02x len %u\n", reg, msg[1].len);
			if (fail_state && (reg == 0x96 || reg == 0x94))
				return -EREMOTEIO;
		}
		if (!snapshot && reg == 0x78)
			pr_notice_once("MID4X10 PMIC voltage read\n");
		if (!snapshot && reg == 0x7a)
			pr_notice_once("MID4X10 PMIC charge read\n");
		if (!snapshot && reg == 0x7c)
			pr_notice_once("MID4X10 PMIC discharge read\n");
		regs[0x82] = READ_ONCE(adc) ? 0xc0 : 0;
		if (reg == 0x95)
			pr_notice("MID4X10 PMIC mode %02x\n", regs[reg]);
		memcpy(msg[1].buf, regs + reg, msg[1].len);
		return 2;
	}
	if (count == 1 && msg->len == 2) {
		value = msg->buf[1];
		pr_notice("MID4X10 PMIC write %02x=%02x\n", reg, value);
		if ((reg >= 0x44 && reg <= 0x47) || reg == 0x4d)
			regs[reg] &= ~value;
		else
			regs[reg] = value;
		return 1;
	}
bad:
	pr_err("MID4X10 PMIC invalid transfer\n");
	return -EIO;
}

static u32 functionality(struct i2c_adapter *bus)
{
	return I2C_FUNC_I2C;
}

static const struct i2c_algorithm algorithm = {
	.xfer = test_xfer,
	.xfer_atomic = test_xfer,
	.functionality = functionality,
};

static struct i2c_adapter adapter = {
	.owner = THIS_MODULE,
	.name = "mid4x10-virtual-pmic",
	.algo = &algorithm,
};

static int __init test_init(void)
{
	int ret;

	if (cycle && discharge)
		return -EINVAL;
	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;
	adapter.dev.of_node = of_find_node_by_path("/mid4x10-test-bus");
	if (!adapter.dev.of_node)
		return -ENODEV;
	snapshot = of_property_read_bool(adapter.dev.of_node, "test-snapshot");
	fail_state = of_property_read_bool(adapter.dev.of_node, "test-fail-state");
	set_input(!discharge);
	/* Start with WLAN released and BT held low. Keep input bits set. */
	regs[0x96] = 0x0d;
	if (of_property_read_bool(adapter.dev.of_node, "test-open-drain"))
		regs[0x95] = 0x85;
	if (of_property_read_bool(adapter.dev.of_node, "test-camera")) {
		regs[0x92] = 0xf8;
		regs[0x93] = of_property_read_bool(adapter.dev.of_node, "test-camera-input") ?
			     0xa1 : 0xa0;
		regs[0x94] = 0x77;
	}
	ret = i2c_add_adapter(&adapter);
	if (ret)
		of_node_put(adapter.dev.of_node);
	return ret;
}

static void __exit test_exit(void)
{
	struct device_node *node = adapter.dev.of_node;

	i2c_del_adapter(&adapter);
	of_node_put(node);
}
module_init(test_init);
module_exit(test_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Diskless AXP192 probe and shutdown bus observer");
