// SPDX-License-Identifier: GPL-2.0-only
/* QEMU only. No I2C bus, hardware GPIO or physical camera is accessed. */
#include <linux/gpio/consumer.h>
#include <linux/gpio/machine.h>
#include <linux/of.h>
#include <linux/platform_device.h>

#include "camera-gpio.h"

struct fake_camera_pmic {
	unsigned int mode[2];
	unsigned int state;
	unsigned int writes;
	unsigned int fail_read;
	bool fail_write;
	bool drop_write;
};

static int fake_read(void *ctx, unsigned int reg, unsigned int *val)
{
	struct fake_camera_pmic *pmic = ctx;

	if (reg == pmic->fail_read)
		return -EIO;
	switch (reg) {
	case AXP192_GPIO1_CTRL:
		*val = pmic->mode[0];
		break;
	case AXP192_GPIO2_CTRL:
		*val = pmic->mode[1];
		break;
	case AXP192_GPIO2_0_STATE:
		*val = pmic->state;
		break;
	default:
		return -EINVAL;
	}
	return 0;
}

static int fake_write(void *ctx, unsigned int reg, unsigned int val)
{
	struct fake_camera_pmic *pmic = ctx;

	pmic->writes++;
	if (reg != AXP192_GPIO2_0_STATE || ((val ^ pmic->state) & ~GENMASK(2, 1)))
		return -EINVAL;
	if (pmic->fail_write)
		return -EIO;
	if (!pmic->drop_write)
		pmic->state = val;
	return 0;
}

static bool fake_volatile(struct device *dev, unsigned int reg)
{
	return reg == AXP192_GPIO2_0_STATE;
}

static const struct regmap_config fake_config = {
	.reg_bits = 8,
	.val_bits = 8,
	.max_register = AXP192_GPIO2_0_STATE,
	.reg_read = fake_read,
	.reg_write = fake_write,
	.volatile_reg = fake_volatile,
	.cache_type = REGCACHE_MAPLE,
};

#define CHECK(cond) do { \
	if (!(cond)) { \
		pr_err("MID4X10: camera GPIO check failed at %d\n", __LINE__); \
		return -EINVAL; \
	} \
} while (0)

static int check_setup(struct device *dev, struct regmap *map,
		       struct fake_camera_pmic *pmic)
{
	struct camera_gpio rejected = {};
	unsigned int val;

	/* Supply stale but valid mode cache entries for both outputs. */
	CHECK(!regmap_read(map, AXP192_GPIO1_CTRL, &val));
	CHECK(!regmap_read(map, AXP192_GPIO2_CTRL, &val));
	for (int i = 0; i < 2; ++i) {
		for (int mode = 1; mode < 8; ++mode) {
			pmic->mode[i] = mode;
			CHECK(camera_gpio_setup(&rejected, dev, map) == -EPERM);
		}
		pmic->mode[i] = 0;
	}
	for (int active = 1; active <= 3; ++active) {
		pmic->state = 0xff & ~(active << 1);
		CHECK(camera_gpio_setup(&rejected, dev, map) == -EBUSY);
	}
	pmic->state = 0xff;
	CHECK(!pmic->writes);
	return 0;
}

static int check_outputs(struct fake_camera_pmic *pmic, struct gpio_desc *line[2])
{
	for (int i = 0; i < 2; ++i) {
		struct gpio_desc *sensor = line[i], *peer = line[1 - i];
		unsigned int mask = BIT(i + 1);

		/* Preserve GPIO0 and all upper bits, independent of input levels. */
		for (unsigned int state = 0; state < 256; ++state) {
			if ((state & 6) != 6)
				continue;
			pmic->state = state;
			pmic->writes = 0;
			CHECK(!gpiod_set_value_cansleep(sensor, 0));
			CHECK(pmic->state == (state & ~mask));
			CHECK(gpiod_get_value_cansleep(sensor) == 0);
			CHECK(gpiod_get_value_cansleep(peer) == 1);
			CHECK(gpiod_set_value_cansleep(peer, 0) == -EBUSY);
			CHECK(pmic->writes == 1 && pmic->state == (state & ~mask));
			CHECK(!gpiod_set_value_cansleep(sensor, 1));
			CHECK(pmic->writes == 2 && pmic->state == state);
		}
		pmic->writes = 0;
		for (int j = 0; j < 2; ++j) {
			pmic->mode[j] = 4;
			CHECK(gpiod_set_value_cansleep(sensor, 0) == -EPERM);
			pmic->mode[j] = 0;
		}
		for (unsigned int reg = AXP192_GPIO1_CTRL; reg <= AXP192_GPIO2_0_STATE; ++reg) {
			pmic->fail_read = reg;
			CHECK(gpiod_set_value_cansleep(sensor, 0) == -EIO);
		}
		pmic->fail_read = 0;
		CHECK(!pmic->writes);
		pmic->fail_write = true;
		CHECK(gpiod_set_value_cansleep(sensor, 0) == -EIO);
		pmic->fail_write = false;
		/* ACK without changing the latch must fail verification. */
		pmic->drop_write = true;
		CHECK(gpiod_set_value_cansleep(sensor, 0) == -EIO);
		pmic->drop_write = false;
		CHECK(pmic->state == 0xff);
		CHECK(!gpiod_set_value_cansleep(sensor, 0));
		pmic->fail_write = true;
		CHECK(gpiod_set_value_cansleep(sensor, 1) == -EIO);
		pmic->fail_write = false;
		CHECK(gpiod_set_value_cansleep(peer, 0) == -EBUSY);
		CHECK(!gpiod_set_value_cansleep(sensor, 1));
		CHECK(pmic->state == 0xff);
	}
	return 0;
}

static int __init test_init(void)
{
	struct fake_camera_pmic pmic = { .mode = { 0xf8, 0xa0 }, .state = 0xff };
	struct camera_gpio cam = {};
	struct platform_device *pdev;
	struct gpio_desc *line[2];
	struct regmap *map;
	int ret;

	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;
	pdev = platform_device_register_simple("mid4x10-camera-gpio-test", -1, NULL, 0);
	if (IS_ERR(pdev))
		return PTR_ERR(pdev);
	map = regmap_init(&pdev->dev, NULL, &pmic, &fake_config);
	if (IS_ERR(map)) {
		ret = PTR_ERR(map);
		goto unregister;
	}
	ret = check_setup(&pdev->dev, map, &pmic);
	if (ret)
		goto release_map;
	pmic.mode[0] = 0xf8;
	pmic.mode[1] = 0xa0;
	ret = camera_gpio_setup(&cam, &pdev->dev, map);
	if (ret)
		goto release_map;
	ret = gpiochip_add_data(&cam.chip, &cam);
	if (ret)
		goto release_map;
	line[0] = gpiochip_request_own_desc(&cam.chip, 0, "front", GPIO_ACTIVE_HIGH, GPIOD_OUT_HIGH);
	if (IS_ERR(line[0])) {
		ret = PTR_ERR(line[0]);
		goto remove_chip;
	}
	line[1] = gpiochip_request_own_desc(&cam.chip, 1, "rear", GPIO_ACTIVE_HIGH, GPIOD_OUT_HIGH);
	if (IS_ERR(line[1])) {
		ret = PTR_ERR(line[1]);
		goto free_front;
	}
	ret = check_outputs(&pmic, line);
	gpiochip_free_own_desc(line[1]);
free_front:
	gpiochip_free_own_desc(line[0]);
remove_chip:
	gpiochip_remove(&cam.chip);
release_map:
	regmap_exit(map);
unregister:
	platform_device_unregister(pdev);
	if (!ret)
		pr_info("MID4X10: simulated AXP192 camera GPIO tests passed\n");
	return ret;
}
module_init(test_init);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("MID4X10 simulated camera powerdown GPIO tests");
