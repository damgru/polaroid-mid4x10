// SPDX-License-Identifier: GPL-2.0-only
// QEMU only. Simulate the SMBus and analog sources, not the input drivers.
#include <linux/i2c.h>
#include <linux/iio/driver.h>
#include <linux/iio/iio.h>
#include <linux/iio/machine.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/property.h>

static u8 regs[256];
static unsigned int frame;
static unsigned int pose;
module_param(pose, uint, 0600);

// Raw chip axes for the four upright rotations, face up and face down.
static const s8 poses[][3] = {
	{-21, 0, 0}, {0, -21, 0}, {21, 0, 0}, {0, 21, 0},
	{0, 0, -21}, {0, 0, 21},
};

static s32 transfer(struct i2c_adapter *bus, u16 addr, unsigned short flags,
		    char rw, u8 reg, int size, union i2c_smbus_data *data)
{
	unsigned int position = READ_ONCE(pose);

	if (addr != 0x3d)
		return -ENXIO;
	if (size == I2C_SMBUS_BYTE_DATA) {
		if (rw == I2C_SMBUS_WRITE) {
			regs[reg] = data->byte;
			if (reg == 0x3f && regs[0x3d] == 0x70 && data->byte == 2) {
				regs[0x3e] = 0x42;
				regs[0x3f] |= BIT(7);
			}
		} else {
			data->byte = regs[reg];
		}
		return 0;
	}
	if (size != I2C_SMBUS_I2C_BLOCK_DATA || rw != I2C_SMBUS_READ ||
	    reg != 0 || data->block[0] != 3 || !(regs[7] & 1) || regs[0x24] != 0x42)
		return -EIO;
	if (position && position <= ARRAY_SIZE(poses)) {
		memcpy(data->block + 1, poses[position - 1], 3);
		return 0;
	}
	data->block[1] = -3;
	data->block[2] = frame++ & 1 ? -5 : 5;
	data->block[3] = 21;
	return 0;
}

static u32 functionality(struct i2c_adapter *bus)
{
	return I2C_FUNC_SMBUS_BYTE_DATA | I2C_FUNC_SMBUS_READ_I2C_BLOCK;
}

static const struct i2c_algorithm algorithm = {
	.smbus_xfer = transfer,
	.functionality = functionality,
};

static struct i2c_adapter adapter = {
	.name = "mid4x10 virtual accelerometer",
	.owner = THIS_MODULE,
	.algo = &algorithm,
};

static int count = 1023;
module_param(count, int, 0600);

static int read_adc(struct iio_dev *dev, const struct iio_chan_spec *chan,
		    int *value, int *value2, long mask)
{
	if (mask == IIO_CHAN_INFO_SCALE) {
		*value = 1800;
		*value2 = 10;
		return IIO_VAL_FRACTIONAL_LOG2;
	}
	if (mask != IIO_CHAN_INFO_RAW)
		return -EINVAL;
	*value = READ_ONCE(count);
	return *value < 0 || *value > 1023 ? -EIO : IIO_VAL_INT;
}

static const struct iio_info adc_info = { .read_raw = read_adc };
static const struct iio_chan_spec channel = {
	.type = IIO_VOLTAGE, .indexed = 1, .channel = 2,
	.datasheet_name = "adc2",
	.info_mask_separate = BIT(IIO_CHAN_INFO_RAW) | BIT(IIO_CHAN_INFO_SCALE),
};
static const struct iio_map maps[] = {
	IIO_MAP("adc2", "adc_keys", "buttons"),
	{}
};

// Pass the key assignments and voltages from the compiled board DTB.
static unsigned int ladder[8];
static unsigned int entries;
module_param_array(ladder, uint, &entries, 0400);
static unsigned int tolerance_uv;
module_param(tolerance_uv, uint, 0400);
static struct property_entry props[4][4];
static struct software_node nodes[4];
static const struct software_node *const group[] = {nodes, nodes + 1, nodes + 2, nodes + 3, NULL};

static int __init test_init(void)
{
	struct i2c_board_info info = { I2C_BOARD_INFO("stk8312", 0x3d) };
	struct platform_device_info keys = {
		.name = "adc_keys", .id = PLATFORM_DEVID_NONE, .swnode = nodes,
	};
	struct platform_device *pdev;
	struct i2c_client *client;
	struct iio_dev *adc;
	int ret, i;

	if (!of_machine_is_compatible("linux,dummy-virt") || entries != ARRAY_SIZE(ladder))
		return -ENODEV;
	ret = i2c_add_adapter(&adapter);
	if (ret)
		return ret;
	client = i2c_new_client_device(&adapter, &info);
	if (IS_ERR(client) || !device_is_bound(&client->dev)) {
		ret = IS_ERR(client) ? PTR_ERR(client) : -ENODEV;
		goto remove_bus;
	}
	adc = devm_iio_device_alloc(&client->dev, 0);
	if (!adc) {
		ret = -ENOMEM;
		goto remove_bus;
	}
	adc->name = "virtual-saradc";
	adc->info = &adc_info;
	adc->modes = INDIO_DIRECT_MODE;
	adc->channels = &channel;
	adc->num_channels = 1;
	ret = devm_iio_device_register(&client->dev, adc);
	if (ret)
		goto remove_bus;
	ret = devm_iio_map_array_register(&client->dev, adc, maps);
	if (ret)
		goto remove_bus;

	props[0][0] = PROPERTY_ENTRY_U32("keyup-threshold-microvolt", ladder[0]);
	props[0][1] = PROPERTY_ENTRY_U32("poll-interval", ladder[1]);
	if (tolerance_uv)
		props[0][2] = PROPERTY_ENTRY_U32("polaroid,press-tolerance-microvolt", tolerance_uv);
	nodes[0].properties = props[0];
	for (i = 1; i <= 3; i++) {
		props[i][0] = PROPERTY_ENTRY_U32("linux,code", ladder[2 * i]);
		props[i][1] = PROPERTY_ENTRY_U32("press-threshold-microvolt", ladder[2 * i + 1]);
		nodes[i].parent = nodes;
		nodes[i].properties = props[i];
	}
	ret = software_node_register_node_group(group);
	if (ret)
		goto remove_bus;
	pdev = platform_device_register_full(&keys);
	if (!IS_ERR(pdev) && device_is_bound(&pdev->dev))
		return 0;
	ret = IS_ERR(pdev) ? PTR_ERR(pdev) : -ENODEV;
	if (!IS_ERR(pdev))
		platform_device_unregister(pdev);
	software_node_unregister_node_group(group);
remove_bus:
	i2c_del_adapter(&adapter);
	return ret;
}
module_init(test_init);
MODULE_DESCRIPTION("QEMU ADC button and STK8312 test sources");
MODULE_LICENSE("GPL");
