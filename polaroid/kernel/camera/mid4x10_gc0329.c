// SPDX-License-Identifier: GPL-2.0-only
// Fixed VGA mode for the MID4x10 parallel front module.
#include <linux/clk.h>
#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/i2c.h>
#include <linux/module.h>
#include <media/v4l2-async.h>
#include <media/v4l2-common.h>
#include <media/v4l2-subdev.h>

struct gc0329 {
	struct v4l2_subdev sd;
	struct media_pad pad;
	struct clk *mclk;
	struct gpio_desc *pwdn;
	bool retry_pwdn;
};

static const u8 vga[][2] = {
#include "vga.inc"
};

static int power_off(struct gc0329 *cam)
{
	int ret = gpiod_set_value_cansleep(cam->pwdn, 1);

	cam->retry_pwdn = ret != 0;
	clk_disable_unprepare(cam->mclk);
	return ret;
}

static int power_on(struct gc0329 *cam)
{
	struct i2c_client *client = v4l2_get_subdevdata(&cam->sd);
	int ret;

	/* A failed stop may have left the sensor active on the shared bus.
	 * Restore the idle latch before supplying MCLK again.
	 */
	if (cam->retry_pwdn) {
		ret = gpiod_set_value_cansleep(cam->pwdn, 1);
		if (ret)
			return ret;
		cam->retry_pwdn = false;
		msleep(20);
	}
	ret = clk_prepare_enable(cam->mclk);
	if (ret)
		return ret;
	ret = gpiod_set_value_cansleep(cam->pwdn, 0);
	if (!ret) {
		msleep(20);
		ret = i2c_smbus_write_byte_data(client, 0xfc, 0x16);
	}
	if (!ret) {
		msleep(20);
		ret = i2c_smbus_read_byte_data(client, 0x00);
		if (ret == 0xc0)
			return 0;
		if (ret >= 0)
			ret = -ENODEV;
	}
	power_off(cam);
	return ret;
}

static int start(struct v4l2_subdev *sd, struct v4l2_subdev_state *state,
		 u32 pad, u64 streams)
{
	struct i2c_client *client = v4l2_get_subdevdata(sd);
	struct gc0329 *cam = container_of(sd, struct gc0329, sd);
	int ret = power_on(cam);

	if (ret)
		return ret;
	for (unsigned int i = 0; i < ARRAY_SIZE(vga); i++) {
		ret = i2c_smbus_write_byte_data(client, vga[i][0], vga[i][1]);
		if (ret) {
			power_off(cam);
			return ret;
		}
	}
	return 0;
}

static int stop(struct v4l2_subdev *sd, struct v4l2_subdev_state *state,
		u32 pad, u64 streams)
{
	struct gc0329 *cam = container_of(sd, struct gc0329, sd);
	int ret = power_off(cam);

	/* The clock is already off. Do not retry an unbalanced disable. */
	if (ret)
		dev_err(sd->dev, "powerdown GPIO failed: %d\n", ret);
	return 0;
}

static int init_state(struct v4l2_subdev *sd, struct v4l2_subdev_state *state)
{
	*v4l2_subdev_state_get_format(state, 0) = (struct v4l2_mbus_framefmt) {
		.code = MEDIA_BUS_FMT_YUYV8_2X8,
		.width = 640,
		.height = 480,
		.field = V4L2_FIELD_NONE,
		.colorspace = V4L2_COLORSPACE_JPEG,
	};
	return 0;
}

static int enum_code(struct v4l2_subdev *sd, struct v4l2_subdev_state *state,
		     struct v4l2_subdev_mbus_code_enum *code)
{
	if (code->index)
		return -EINVAL;
	code->code = MEDIA_BUS_FMT_YUYV8_2X8;
	return 0;
}

static int enum_size(struct v4l2_subdev *sd, struct v4l2_subdev_state *state,
		     struct v4l2_subdev_frame_size_enum *size)
{
	if (size->index || size->code != MEDIA_BUS_FMT_YUYV8_2X8)
		return -EINVAL;
	size->min_width = size->max_width = 640;
	size->min_height = size->max_height = 480;
	return 0;
}

static const struct v4l2_subdev_internal_ops internal_ops = {
	.init_state = init_state,
};

static const struct v4l2_subdev_pad_ops pad_ops = {
	.enum_mbus_code = enum_code,
	.enum_frame_size = enum_size,
	.get_fmt = v4l2_subdev_get_fmt,
	.set_fmt = v4l2_subdev_get_fmt,
	.enable_streams = start,
	.disable_streams = stop,
};

static const struct v4l2_subdev_ops ops = {
	.pad = &pad_ops,
};

static int probe(struct i2c_client *client)
{
	struct device *dev = &client->dev;
	struct gc0329 *cam;
	int ret;

	if (client->addr != 0x31 ||
	    !i2c_check_functionality(client->adapter, I2C_FUNC_SMBUS_BYTE_DATA))
		return -ENODEV;
	cam = devm_kzalloc(dev, sizeof(*cam), GFP_KERNEL);
	if (!cam)
		return -ENOMEM;
	cam->pwdn = devm_gpiod_get(dev, "powerdown", GPIOD_OUT_HIGH);
	if (IS_ERR(cam->pwdn))
		return PTR_ERR(cam->pwdn);
	cam->mclk = devm_clk_get(dev, NULL);
	if (IS_ERR(cam->mclk))
		return PTR_ERR(cam->mclk);
	if (clk_get_rate(cam->mclk) != 24000000)
		return -EINVAL;
	v4l2_i2c_subdev_init(&cam->sd, client, &ops);
	ret = power_on(cam);
	if (ret)
		return ret;
	ret = power_off(cam);
	if (ret)
		return ret;
	cam->sd.internal_ops = &internal_ops;
	cam->sd.flags |= V4L2_SUBDEV_FL_HAS_DEVNODE;
	cam->sd.entity.function = MEDIA_ENT_F_CAM_SENSOR;
	cam->pad.flags = MEDIA_PAD_FL_SOURCE;
	ret = media_entity_pads_init(&cam->sd.entity, 1, &cam->pad);
	if (ret)
		return ret;
	ret = v4l2_subdev_init_finalize(&cam->sd);
	if (ret)
		goto clean;
	ret = v4l2_async_register_subdev_sensor(&cam->sd);
	if (!ret)
		return 0;
	v4l2_subdev_cleanup(&cam->sd);
clean:
	media_entity_cleanup(&cam->sd.entity);
	return ret;
}

static void remove_sensor(struct i2c_client *client)
{
	struct v4l2_subdev *sd = i2c_get_clientdata(client);

	v4l2_async_unregister_subdev(sd);
	if (v4l2_subdev_is_streaming(sd))
		v4l2_subdev_disable_streams(sd, 0, 1);
	v4l2_subdev_cleanup(sd);
	media_entity_cleanup(&sd->entity);
}

static const struct of_device_id match[] = {
	{ .compatible = "galaxycore,gc0329" }, {}
};
MODULE_DEVICE_TABLE(of, match);

static const struct i2c_device_id ids[] = {
	{ "mid4x10-gc0329" }, {}
};
MODULE_DEVICE_TABLE(i2c, ids);

static struct i2c_driver gc0329_driver = {
	.driver = { .name = "mid4x10-gc0329", .of_match_table = match },
	.probe = probe,
	.remove = remove_sensor,
	.id_table = ids,
};
module_i2c_driver(gc0329_driver);
MODULE_DESCRIPTION("MID4x10 GC0329 parallel VGA camera sensor");
MODULE_LICENSE("GPL");
