// SPDX-License-Identifier: GPL-2.0-only
// QEMU only. Run the separate sensor driver via Linux I2C, clk and gpiolib.
#include <linux/clk-provider.h>
#include <linux/clkdev.h>
#include <linux/gpio/driver.h>
#include <linux/gpio/machine.h>
#include <linux/i2c.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/property.h>
#include <media/v4l2-subdev.h>

#include "camera-pmic-test.h"

static int chip = 0xc0, fail_at = -1;
static unsigned int writes;
static struct clk_hw *clock_hw;
static const u8 expected[][2] = {
#include "vga.inc"
};

static struct fake_camera_pmic pmic = { .state = 0xff, .front_writes = &writes };
static struct camera_gpio pins;

static bool front_idle(void)
{
	return pmic.state & BIT(1);
}

static struct gpiod_lookup_table lookup = {
	.table = {
		GPIO_LOOKUP("virtual-camera", 0, "powerdown", GPIO_ACTIVE_HIGH),
		{}
	},
};

static int transfer(struct i2c_adapter *bus, u16 addr, unsigned short flags,
		    char rw, u8 reg, int size, union i2c_smbus_data *data)
{
	if (addr != 0x31 || size != I2C_SMBUS_BYTE_DATA || front_idle() ||
	    !(pmic.state & BIT(2)) ||
	    !clk_hw_is_prepared(clock_hw))
		return -ENXIO;
	if (rw == I2C_SMBUS_READ) {
		if (writes != 1 || reg || chip < 0)
			return -EIO;
		data->byte = chip;
		return 0;
	}
	if (writes == fail_at)
		return -EREMOTEIO;
	if (!writes) {
		if (reg != 0xfc || data->byte != 0x16)
			return -EINVAL;
	} else if (writes > ARRAY_SIZE(expected) ||
		   reg != expected[writes-1][0] || data->byte != expected[writes-1][1]) {
		return -EINVAL;
	}
	writes++;
	return 0;
}

static u32 functionality(struct i2c_adapter *bus)
{
	return I2C_FUNC_SMBUS_BYTE_DATA;
}

static const struct i2c_algorithm algorithm = {
	.smbus_xfer = transfer,
	.functionality = functionality,
};

static struct i2c_adapter adapter = {
	.name = "virtual CIF",
	.owner = THIS_MODULE,
	.algo = &algorithm,
};

#define CHECK(cond) do { if (!(cond)) { \
	pr_err("GC0329 test failed at %d: %s\n", __LINE__, #cond); \
	return -EINVAL; \
} } while (0)

static int exercise(struct i2c_client *client)
{
	struct v4l2_subdev_format fmt = {
		.which = V4L2_SUBDEV_FORMAT_ACTIVE,
		.format.width = 1920, .format.height = 1080,
	};
	struct v4l2_subdev *sd = i2c_get_clientdata(client);
	static const int ids[] = { 0x42, -1, 0xc0, 0xc0, 0xc0 };
	static const int results[] = { -ENODEV, -EIO, -EREMOTEIO, 0, 0 };

	CHECK(client->dev.driver && sd && writes == 1 && front_idle());
	CHECK(!v4l2_subdev_call_state_active(sd, pad, set_fmt, &fmt));
	CHECK(fmt.format.width == 640 && fmt.format.height == 480 &&
	      fmt.format.code == MEDIA_BUS_FMT_YUYV8_2X8);
	for (int i = 0; i < ARRAY_SIZE(ids); i++) {
		int ret;

		chip = ids[i];
		writes = 0;
		fail_at = i == 2 ? 80 : -1;
		ret = v4l2_subdev_enable_streams(sd, 0, 1);
		CHECK(ret == results[i]);
		if (!ret) {
			CHECK(!front_idle() && writes == 193 && v4l2_subdev_is_streaming(sd));
			CHECK(!v4l2_subdev_disable_streams(sd, 0, 1));
		} else {
			CHECK(writes == (i == 2 ? 80 : 1));
		}
		CHECK(front_idle() && !clk_hw_is_prepared(clock_hw) && !v4l2_subdev_is_streaming(sd));
	}
	/* A busy rear line must block front sensor traffic. */
	pmic.state &= ~BIT(2);
	writes = 0;
	CHECK(v4l2_subdev_enable_streams(sd, 0, 1) == -EBUSY);
	CHECK(!writes && front_idle() && !clk_hw_is_prepared(clock_hw));
	pmic.state |= BIT(2);
	CHECK(!v4l2_subdev_enable_streams(sd, 0, 1));
	pmic.fail_write = true;
	CHECK(!v4l2_subdev_disable_streams(sd, 0, 1));
	CHECK(!front_idle() && !clk_hw_is_prepared(clock_hw));
	CHECK(v4l2_subdev_enable_streams(sd, 0, 1) == -EIO);
	CHECK(!front_idle() && !clk_hw_is_prepared(clock_hw) && writes == 193);
	pmic.fail_write = false;
	CHECK(!v4l2_subdev_enable_streams(sd, 0, 1));
	CHECK(!front_idle() && writes == 193);
	CHECK(!v4l2_subdev_disable_streams(sd, 0, 1));
	CHECK(pmic.state == 0xff && !clk_hw_is_prepared(clock_hw));
	pr_info("GC0329 AXP192 peer exclusion and powerdown recovery verified\n");
	pr_info("GC0329 VGA YUYV verified: ID, read/write faults, two restarts\n");
	return 0;
}

#ifdef MID4X10_CIF_LINK
#include "graph.h"
#endif

static int __init test_camera(void)
{
#ifndef MID4X10_CIF_LINK
	static const struct software_node nodes[] = { { .name = "virtual-gc0329" } };
#endif
	const struct i2c_board_info info = {
		I2C_BOARD_INFO("mid4x10-gc0329", 0x31),
		.swnode = &nodes[0],
	};
	struct i2c_client *client;
	struct clk_lookup *ref;
	struct regmap *map;
	static char name[32];
	int ret;

	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;
	ret = i2c_add_adapter(&adapter);
	if (ret)
		return ret;
	snprintf(name, sizeof(name), "%d-0031", adapter.nr);
	map = regmap_init(&adapter.dev, NULL, &pmic, &fake_config);
	if (IS_ERR(map)) {
		ret = PTR_ERR(map);
		goto del_bus;
	}
	ret = camera_gpio_setup(&pins, &adapter.dev, map);
	if (ret)
		goto del_map;
	pins.chip.label = "virtual-camera";
	ret = gpiochip_add_data(&pins.chip, &pins);
	if (ret)
		goto del_map;
	lookup.dev_id = name;
	gpiod_add_lookup_table(&lookup);
	clock_hw = clk_hw_register_fixed_rate(NULL, "virtual-mclk", NULL, 0, 24000000);
	if (IS_ERR(clock_hw)) {
		ret = PTR_ERR(clock_hw);
		goto del_gpio;
	}
	ref = clkdev_hw_create(clock_hw, NULL, "%s", name);
	if (!ref) {
		ret = -ENOMEM;
		goto del_clk;
	}
#ifdef MID4X10_CIF_LINK
	ret = software_node_register_node_group(group);
	if (ret)
		goto drop_ref;
#endif
	client = i2c_new_client_device(&adapter, &info);
	if (IS_ERR(client)) {
		ret = PTR_ERR(client);
	} else {
		ret = exercise(client);
#ifdef MID4X10_CIF_LINK
		if (!ret)
			ret = exercise_graph(client);
		if (!ret && live)
			return 0;
#endif
		i2c_unregister_device(client);
	}
#ifdef MID4X10_CIF_LINK
	software_node_unregister_node_group(group);
drop_ref:
#endif
	clkdev_drop(ref);
del_clk:
	clk_hw_unregister_fixed_rate(clock_hw);
del_gpio:
	gpiod_remove_lookup_table(&lookup);
	gpiochip_remove(&pins.chip);
del_map:
	regmap_exit(map);
del_bus:
	i2c_del_adapter(&adapter);
	return ret;
}
module_init(test_camera);
MODULE_DESCRIPTION("QEMU GC0329 V4L2 and I2C fault tests");
MODULE_LICENSE("GPL");
