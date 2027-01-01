// SPDX-License-Identifier: GPL-2.0-only
// QEMU only. No physical adapter, GPIO, IRQ line or firmware execution.
#include <linux/i2c.h>
#include <linux/interrupt.h>
#include <linux/irq.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/pm.h>
#include <linux/property.h>
#include <linux/unaligned.h>
#if IS_REACHABLE(CONFIG_VIRTIO)
#include <linux/input-event-codes.h>
#include <linux/virtio.h>
#include <linux/virtio_config.h>
#include <linux/virtio_ids.h>
#include <linux/virtio_input.h>
#endif

static int irq;
static unsigned int frame;
static bool resume_test;
module_param(resume_test, bool, 0400);
static bool resume_fault;
module_param(resume_fault, bool, 0400);
static bool fail_reset;
static bool status_fault;
module_param(status_fault, bool, 0400);
static unsigned int faulty_reads, fw_attempts;
static int status_result;
static bool stock_resume;
module_param(stock_resume, bool, 0400);
static unsigned int power_writes;
static bool replay;
module_param(replay, bool, 0400);
static bool qmp_once;
module_param(qmp_once, bool, 0400);
static bool raw_axes;
module_param(raw_axes, bool, 0400);

// GSL reports little-endian Y, X with a four-bit contact number.
// Reverse contact order during motion, then lift only the left finger.
static const u8 frames[][12] = {
	{ 0 },
	{ 1, 0, 0, 0, 240, 0, 144, 0x11 },
	{ 2, 0, 0, 0, 100, 0, 100, 0x10, 124, 1, 188, 0x22 },
	{ 2, 0, 0, 0, 224, 1, 32, 0x23, 0, 0, 0, 0x10 },
	{ 1, 0, 0, 0, 210, 1, 12, 0x23 },
};
/* Synthetic GSL inputs used by the stock ARM IRQ replay, without IDs. */
static const u8 raw_frames[][12] = {
	{ 0 },
	{ 1, 0, 0, 0, 240, 0, 144, 1 }, /* (400, 240) */
	{ 2, 0, 0, 0, 192, 1, 64, 3, 0, 1, 0, 2 }, /* (832, 448), (512, 256) */
};
/* Four corners with one-unit overshoot on both axes, then centre. */
static const u8 edges[] = {
	5, 0, 0, 0,
	0, 0, 0, 0,
	0, 0, 129, 6,
	129, 3, 0, 0,
	129, 3, 129, 6,
	192, 1, 64, 3,
};
static unsigned int records, ready_reads, lost_reads;
#define FW_RECORDS (148 * 33)

/* Validate page selections on the wire, including the non-linear prefix.
 * The final page marker describes the firmware, not the physical chip ID.
 */
static bool valid_record(u8 reg, u32 value)
{
	static const u8 prefix[] = { 2, 3, 4, 5, 6, 7, 8, 9, 30, 31, 0, 1, 26, 27, 28, 29 };
	unsigned int index = records / 33;
	unsigned int slot = records % 33;
	unsigned int page = index < ARRAY_SIZE(prefix) ? prefix[index] : index + 16;

	if (index >= 148)
		return false;
	if (!slot)
		return reg == 0xf0 && value == page;
	if (reg != (slot - 1) * 4)
		return false;
	if (page == 6 && reg == 0x24)
		return value == 480;
	if (page == 6 && reg == 0x28)
		return value == 800;
	if (page == 0xa3 && reg == 0)
		return value == 0x3670;
	return true;
}

static int transfer(struct i2c_adapter *bus, struct i2c_msg *msg, int count)
{
	u8 reg;

	if (!msg[0].len || msg[0].addr != 0x40 || msg[0].flags & I2C_M_RD)
		return -EINVAL;
	reg = msg[0].buf[0];
	if (count == 1) {
		if (stock_resume && reg == 0xbc && ready_reads) {
			if (msg[0].len != 5 || get_unaligned_le32(msg[0].buf + 1)) {
				pr_err("mid4x10: expected four zero bytes at 0xbc on resume\n");
				return -EINVAL;
			}
			power_writes++;
			if (fail_reset) {
				fail_reset = false;
				return -EIO;
			}
			return 1;
		}
		if (!stock_resume && fail_reset && msg[0].len == 2 && reg == 0xe0 && msg[0].buf[1] == 0x88) {
			fail_reset = false;
			return -EIO;
		}
		if (msg[0].len == 5) {
			fw_attempts++;
			if (!valid_record(reg, get_unaligned_le32(msg[0].buf + 1)))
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
	if (reg == 0xb0 && msg[1].len == 4) {
		if (resume_test && !records && ready_reads == 2 && !lost_reads) {
			/* A successful transfer with a cleared controller status. */
			lost_reads++;
			return 2;
		}
		if (records != FW_RECORDS)
			return -EINVAL;
		if (!ready_reads++)
			pr_info("mid4x10: firmware profile 0x3670, axes 800x480, %u writes\n", records);
		memset(msg[1].buf, 0x5a, 4);
	} else if (reg == 0x80 && msg[1].len >= sizeof(frames[0])) {
		const u8 (*samples)[12] = raw_axes ? raw_frames : frames;
		unsigned int index = READ_ONCE(frame);

		if (raw_axes && index >= ARRAY_SIZE(raw_frames)) {
			if (msg[1].len != sizeof(edges))
				return -EINVAL;
			memcpy(msg[1].buf, edges, sizeof(edges));
			if (index == ARRAY_SIZE(raw_frames) + 1)
				msg[1].buf[0] = 6; /* No sixth record on the wire. */
		} else {
			memcpy(msg[1].buf, samples[index], sizeof(frames[0]));
		}
	} else if (reg != 0xfc || msg[1].len != 4) {
		return -EINVAL;
	}
	return 2;
}

static u32 functionality(struct i2c_adapter *bus)
{
	return I2C_FUNC_I2C | I2C_FUNC_SMBUS_EMUL;
}

/* Only native SMBus can report a short byte count to the client.
 * Fall back to the existing I2C emulation for all ordinary operations.
 */
static int status_xfer(struct i2c_adapter *bus, u16 addr, unsigned short flags,
		       char rw, u8 reg, int size, union i2c_smbus_data *data)
{
	if (!faulty_reads || reg != 0xb0 || rw != I2C_SMBUS_READ ||
	    size != I2C_SMBUS_I2C_BLOCK_DATA)
		return -EOPNOTSUPP;
	if (addr != 0x40 || data->block[0] != 4)
		return -EINVAL;
	faulty_reads--;
	if (status_result < 0)
		return status_result;
	data->block[0] = status_result;
	memset(&data->block[1], 0x5a, status_result);
	return 0;
}

static const struct i2c_algorithm algorithm = {
	.smbus_xfer = status_xfer,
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

static const struct property_entry stock_props[] = {
	PROPERTY_ENTRY_U32("silead,max-fingers", 5),
	PROPERTY_ENTRY_STRING("firmware-name", "midb147pce51.fw"),
	PROPERTY_ENTRY_U32("touchscreen-size-x", 801),
	PROPERTY_ENTRY_U32("touchscreen-size-y", 481),
	PROPERTY_ENTRY_BOOL("polaroid,resume-power-word"),
	{}
};
static const struct software_node stock_node = { .properties = stock_props };

static const struct property_entry raw_props[] = {
	PROPERTY_ENTRY_STRING("firmware-name", "midb147pce51.fw"),
	PROPERTY_ENTRY_U32("silead,max-fingers", 5),
	PROPERTY_ENTRY_U32("touchscreen-size-x", 1665),
	PROPERTY_ENTRY_U32("touchscreen-size-y", 897),
	PROPERTY_ENTRY_BOOL("touchscreen-inverted-x"),
	PROPERTY_ENTRY_BOOL("touchscreen-inverted-y"),
	{}
};

static const struct software_node raw_node = { .properties = raw_props };
static const struct software_node node = { .properties = props };
static struct irq_chip chip = { .name = "mid4x10-test" };

static void replay_frame(struct work_struct *work);
static DECLARE_DELAYED_WORK(gesture, replay_frame);

static void replay_frame(struct work_struct *work)
{
	static unsigned int step;
	int ret;

	WRITE_ONCE(frame, step % ARRAY_SIZE(frames));
	ret = generic_handle_irq_safe(irq);
	synchronize_irq(irq);
	if (qmp_once) {
		if (ret)
			pr_err("mid4x10: replay IRQ failed\n");
		else if (++step <= ARRAY_SIZE(frames))
			schedule_delayed_work(&gesture, msecs_to_jiffies(150));
		else
			pr_info("mid4x10: one replay completed\n");
	} else if (++step < 301) {
		schedule_delayed_work(&gesture, msecs_to_jiffies(100));
	}
}

/* Keep the real evdev client open across a simulated driver PM cycle. */
static int cycle_contacts(void)
{
#ifdef CONFIG_PM_SLEEP
	struct device *dev;
	char name[32];
	int ret = -ENODEV;

	snprintf(name, sizeof(name), "%d-0040", adapter.nr);
	dev = device_find_child_by_name(&adapter.dev, name);
	if (!dev)
		return -ENODEV;
	device_lock(dev);
	if (device_is_bound(dev)) {
		ret = pm_generic_suspend(dev);
		if (!ret) {
			/* Fingers lifted while asleep, without a release IRQ. */
			WRITE_ONCE(frame, 0);
			ret = pm_generic_resume(dev);
		}
	}
	device_unlock(dev);
	put_device(dev);
	return ret;
#else
	return -EOPNOTSUPP;
#endif
}

static int trigger(const char *value, const struct kernel_param *param)
{
	bool down;
	int ret;

	if (replay || qmp_once || irq <= 0)
		return -EINVAL;
	if (sysfs_streq(value, "cycle"))
		return cycle_contacts();
	if (raw_axes && sysfs_streq(value, "edges"))
		WRITE_ONCE(frame, ARRAY_SIZE(raw_frames));
	else if (raw_axes && sysfs_streq(value, "excess"))
		WRITE_ONCE(frame, ARRAY_SIZE(raw_frames) + 1);
	else if (sysfs_streq(value, "pair"))
		WRITE_ONCE(frame, 2);
	else if (!kstrtobool(value, &down))
		WRITE_ONCE(frame, down);
	else
		return -EINVAL;
	ret = generic_handle_irq_safe(irq);
	synchronize_irq(irq);
	return ret;
}

static const struct kernel_param_ops ops = { .set = trigger };
module_param_cb(contact, &ops, NULL, 0200);

#if IS_REACHABLE(CONFIG_VIRTIO)
/* A private QEMU keyboard is a one-shot trigger, never an Android keyboard.
 * Deliberately drain only a bounded batch. No automatic replay on timeout.
 */
static atomic_t consumed = ATOMIC_INIT(0);
static DEFINE_SPINLOCK(gate_lock);

static void receive(struct virtqueue *vq)
{
	struct virtio_input_event *ev;
	unsigned long flags;
	unsigned int len;

	spin_lock_irqsave(&gate_lock, flags);
	while ((ev = virtqueue_get_buf(vq, &len))) {
		if (len == sizeof(*ev) && le16_to_cpu(ev->type) == EV_KEY &&
		    le16_to_cpu(ev->code) == KEY_F12 &&
		    le32_to_cpu(ev->value) == 1 &&
		    atomic_cmpxchg(&consumed, 0, 1) == 0) {
			pr_info("mid4x10: replay requested\n");
			schedule_delayed_work(&gesture, msecs_to_jiffies(150));
		}
	}
	spin_unlock_irqrestore(&gate_lock, flags);
}

static bool qemu_keyboard(struct virtio_device *dev)
{
	static const char expected[] = "QEMU Virtio Keyboard";
	char name[sizeof(expected)] = {};
	u8 select = VIRTIO_INPUT_CFG_ID_NAME, subsel = 0, size;

	if (!virtio_has_feature(dev, VIRTIO_F_VERSION_1))
		return false;
	virtio_cwrite_le(dev, struct virtio_input_config, select, &select);
	virtio_cwrite_le(dev, struct virtio_input_config, subsel, &subsel);
	virtio_cread_le(dev, struct virtio_input_config, size, &size);
	if (size != sizeof(expected) - 1 && size != sizeof(expected))
		return false;
	virtio_cread_bytes(dev, offsetof(struct virtio_input_config, u.string),
			   name, size);
	return !memcmp(name, expected, sizeof(name));
}

static int gate_probe(struct virtio_device *dev)
{
	struct virtqueue_info info[] = {
		{ "events", receive }, { "status", NULL },
	};
	struct virtqueue *vq[2];
	unsigned long flags;
	int i, ret;

	if (!qemu_keyboard(dev))
		return -ENODEV;
	ret = virtio_find_vqs(dev, ARRAY_SIZE(vq), vq, info, NULL);
	if (ret)
		return ret;
	for (i = 0; i < 16; ++i) {
		struct virtio_input_event *ev;
		struct scatterlist sg;

		ev = devm_kzalloc(&dev->dev, sizeof(*ev), GFP_KERNEL);
		if (!ev) {
			ret = -ENOMEM;
			goto drop;
		}
		sg_init_one(&sg, ev, sizeof(*ev));
		ret = virtqueue_add_inbuf(vq[0], &sg, 1, ev, GFP_KERNEL);
		if (ret)
			goto drop;
	}
	virtio_device_ready(dev);
	spin_lock_irqsave(&gate_lock, flags);
	virtqueue_kick(vq[0]);
	spin_unlock_irqrestore(&gate_lock, flags);
	pr_info("mid4x10: virtual touch waiting for host\n");
	return 0;

drop:
	while (virtqueue_detach_unused_buf(vq[0]))
		;
	dev->config->del_vqs(dev);
	return ret;
}

static void gate_remove(struct virtio_device *dev)
{
	virtio_reset_device(dev);
	dev->config->del_vqs(dev);
}

static const struct virtio_device_id gate_ids[] = {
	{ VIRTIO_ID_INPUT, VIRTIO_DEV_ANY_ID }, {}
};

static struct virtio_driver gate = {
	.driver.name = "mid4x10-test-trigger",
	.id_table = gate_ids,
	.probe = gate_probe,
	.remove = gate_remove,
};
#endif

#ifdef CONFIG_PM_SLEEP
/* One transient error, then four incomplete words and a transport error,
 * each followed by a retry. The final clean resume must restore touch.
 */
static int __init check_status_faults(struct device *dev, struct irq_data *data)
{
	static const int results[] = { -EREMOTEIO, 0, 1, 2, 3, -EREMOTEIO, 4 };
	unsigned int writes = fw_attempts;
	unsigned int ready = ready_reads;
	unsigned int i;

	for (i = 0; i < ARRAY_SIZE(results); i++) {
		int expected = 0;
		int ret;

		ret = pm_generic_suspend(dev);
		if (ret || !irqd_irq_disabled(data))
			return -EIO;
		status_result = results[i];
		if (!i) {
			faulty_reads = 1;
		} else if (status_result != 4) {
			faulty_reads = 2;
			expected = status_result < 0 ? status_result : -EIO;
		}
		ret = pm_generic_resume(dev);
		if (!expected)
			ready++;
		if (ret != expected || faulty_reads || fw_attempts != writes ||
		    ready_reads != ready || irqd_irq_disabled(data) != !!expected) {
			pr_err("mid4x10: status fault case %u returned %d, expected %d\n",
			       i, ret, expected);
			return -EINVAL;
		}
	}
	pr_info("mid4x10: short status and bus errors handled without firmware writes, IRQ restored\n");
	return 0;
}
#endif

/* Exercise the real driver's callbacks before making the IRQ trigger
 * available. No system sleep, regulator changes or physical I2C bus.
 */
static int __init check_resume(struct device *dev)
{
#ifdef CONFIG_PM_SLEEP
	struct irq_data *data = irq_get_irq_data(irq);
	int cycle, ret;

	if (!data || ready_reads != 1 || records != FW_RECORDS)
		return -EINVAL;
	for (cycle = 0; cycle < 2; cycle++) {
		ret = pm_generic_suspend(dev);
		if (ret)
			return ret;
		if (!irqd_irq_disabled(data))
			return -EIO;
		if (cycle)
			records = 0;
		ret = pm_generic_resume(dev);
		if (ret)
			return ret;
		if (irqd_irq_disabled(data) || records != FW_RECORDS ||
		    ready_reads != cycle + 2 || lost_reads != cycle)
			return -EIO;
		pr_info("mid4x10: resume %s firmware, IRQ restored\n",
			cycle ? "reloaded" : "retained");
	}
	if (resume_fault) {
		ret = pm_generic_suspend(dev);
		if (ret || !irqd_irq_disabled(data))
			return -EIO;
		fail_reset = true;
		ret = pm_generic_resume(dev);
		if (ret != -EIO || fail_reset || !irqd_irq_disabled(data) || ready_reads != 3)
			return -EINVAL;
		pr_info("mid4x10: reset failed, IRQ masked\n");
		ret = pm_generic_suspend(dev);
		if (ret || !irqd_irq_disabled(data))
			return -EIO;
		ret = pm_generic_resume(dev);
		if (ret || irqd_irq_disabled(data) || ready_reads != 4 || records != FW_RECORDS) {
			pr_err("mid4x10: failed to restore touch after reset error\n");
			return -EIO;
		}
		pr_info("mid4x10: next resume restored IRQ after reset error\n");
	}
	if (status_fault)
		return check_status_faults(dev, data);
	return 0;
#else
	return -EOPNOTSUPP;
#endif
}

static int __init touch_test_init(void)
{
	struct i2c_board_info info = {
		I2C_BOARD_INFO("gsl3670", 0x40), // simulated model only
		.swnode = raw_axes ? &raw_node : &node,
	};
	struct i2c_client *client;
	int ret;

	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;
	if (stock_resume) {
		if (!resume_test || raw_axes)
			return -EINVAL;
		info.swnode = &stock_node;
	}
	if (raw_axes && (qmp_once || replay))
		return -EINVAL;
	if ((qmp_once && replay) || ((resume_fault || status_fault) && !resume_test))
		return -EINVAL;
	if (qmp_once && (!IS_REACHABLE(CONFIG_VIRTIO) || IS_ENABLED(CONFIG_VIRTIO_INPUT)))
		return -EOPNOTSUPP;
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
	if (!IS_ERR(client) && device_is_bound(&client->dev)) {
		if (resume_test) {
			device_lock(&client->dev);
			ret = device_is_bound(&client->dev) ? check_resume(&client->dev) : -ENODEV;
			device_unlock(&client->dev);
			if (ret)
				goto drop_adapter;
		}
		if (stock_resume) {
			/* Retained, lost, reload retry, optional fault and recovery. */
			if (power_writes != (resume_fault ? 5 : 3) + (status_fault ? 7 : 0)) {
				ret = -EINVAL;
				goto drop_adapter;
			}
			pr_info("mid4x10: %u four-byte resume writes at 0xbc\n", power_writes);
		}
		if (replay)
			schedule_delayed_work(&gesture, msecs_to_jiffies(100));
#if IS_REACHABLE(CONFIG_VIRTIO)
		if (qmp_once) {
			ret = register_virtio_driver(&gate);
			if (ret)
				goto drop_adapter;
		}
#endif
		return 0;
	}
	ret = IS_ERR(client) ? PTR_ERR(client) : -ENODEV;
drop_adapter:
	i2c_del_adapter(&adapter);
free_irq_desc:
	irq_set_chip_and_handler(irq, NULL, NULL);
	irq_free_desc(irq);
	return ret;
}
module_init(touch_test_init);
MODULE_DESCRIPTION("QEMU virtual I2C and IRQ fixture for MID4X10 Silead tests");
MODULE_LICENSE("GPL");
