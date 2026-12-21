// SPDX-License-Identifier: GPL-2.0-only
/* AXP192, not AXP202. Both current channels use five low bits. */
#include <linux/devm-helpers.h>
#include <linux/mfd/axp20x.h>
#include <linux/power_supply.h>
#include <linux/regmap.h>

struct monitor {
	struct regmap *map;
	struct power_supply *battery, *ac, *usb;
	struct delayed_work poll;
	int previous;
};

/* Stock MIDB147PCE51 open-circuit curve. Terminal voltage is only
 * an estimate under load. Do not use this for charge control.
 */
static int capacity_mv(int mv)
{
	static const u16 voltage[] = {
		3132, 3273, 3414, 3555, 3625, 3660, 3696, 3731,
		3766, 3801, 3836, 3872, 3942, 4012, 4083, 4153,
	};
	static const u8 percent[] = {
		0, 0, 0, 2, 7, 13, 16, 26, 36, 46, 53, 61, 73, 84, 92, 100,
	};
	int i;

	if (mv <= voltage[0])
		return 0;
	for (i = 1; i < ARRAY_SIZE(voltage); i++)
		if (mv <= voltage[i])
			return percent[i - 1] + DIV_ROUND_CLOSEST(
				(mv - voltage[i - 1]) * (percent[i] - percent[i - 1]),
				voltage[i] - voltage[i - 1]);
	return 100;
}

static int read_adc(struct regmap *map, int bit, int reg, int low, int *out)
{
	unsigned int enabled;
	u8 data[2];
	int ret;

	/* The MFD caches ADC_EN1 even if the PMIC lost its configuration. */
	ret = regmap_read_bypassed(map, AXP20X_ADC_EN1, &enabled);
	if (ret)
		return ret;
	if (!(enabled & BIT(bit)))
		return -ENODATA;
	ret = regmap_bulk_read(map, reg, data, sizeof(data));
	if (!ret)
		*out = (data[0] << low) | (data[1] & (BIT(low) - 1));
	return ret;
}

static int battery_get(struct power_supply *psy, enum power_supply_property prop,
		       union power_supply_propval *val)
{
	struct monitor *m = power_supply_get_drvdata(psy);
	int ret, charge, discharge, voltage;
	u8 state[2];

	ret = regmap_bulk_read(m->map, AXP20X_PWR_INPUT_STATUS, state, 2);
	if (ret)
		return ret;
	if (prop == POWER_SUPPLY_PROP_PRESENT) {
		val->intval = !!(state[1] & BIT(5));
		return 0;
	}
	if (!(state[1] & BIT(5)))
		return -ENODATA;
	switch (prop) {
	case POWER_SUPPLY_PROP_STATUS:
		if (state[1] & BIT(6))
			val->intval = POWER_SUPPLY_STATUS_CHARGING;
		else if (state[0] & (BIT(6) | BIT(4)))
			val->intval = POWER_SUPPLY_STATUS_NOT_CHARGING;
		else
			val->intval = POWER_SUPPLY_STATUS_DISCHARGING;
		return 0;
	case POWER_SUPPLY_PROP_TECHNOLOGY:
		val->intval = POWER_SUPPLY_TECHNOLOGY_LION;
		return 0;
	case POWER_SUPPLY_PROP_VOLTAGE_NOW:
	case POWER_SUPPLY_PROP_CAPACITY:
		ret = read_adc(m->map, 7, AXP20X_BATT_V_H, 4, &voltage);
		if (ret)
			return ret;
		if (!voltage)
			return -ENODATA;
		val->intval = prop == POWER_SUPPLY_PROP_CAPACITY ?
			capacity_mv(voltage * 11 / 10) : voltage * 1100;
		return 0;
	case POWER_SUPPLY_PROP_CURRENT_NOW:
		ret = read_adc(m->map, 6, AXP20X_BATT_CHRG_I_H, 5, &charge);
		if (ret)
			return ret;
		ret = read_adc(m->map, 6, AXP20X_BATT_DISCHRG_I_H, 5, &discharge);
		if (ret)
			return ret;
		val->intval = (charge - discharge) * 500;
		return 0;
	default:
		return -EINVAL;
	}
}

static int input_get(struct power_supply *psy, enum power_supply_property prop,
		     union power_supply_propval *val)
{
	struct monitor *m = power_supply_get_drvdata(psy);
	bool ac = psy->desc->type == POWER_SUPPLY_TYPE_MAINS;
	unsigned int state;
	int ret;

	ret = regmap_read(m->map, AXP20X_PWR_INPUT_STATUS, &state);
	if (ret)
		return ret;
	switch (prop) {
	case POWER_SUPPLY_PROP_PRESENT:
		val->intval = !!(state & BIT(ac ? 7 : 5));
		return 0;
	case POWER_SUPPLY_PROP_ONLINE:
		val->intval = !!(state & BIT(ac ? 6 : 4));
		return 0;
	default:
		return -EINVAL;
	}
}

static const enum power_supply_property battery_props[] = {
	POWER_SUPPLY_PROP_PRESENT, POWER_SUPPLY_PROP_STATUS,
	POWER_SUPPLY_PROP_TECHNOLOGY, POWER_SUPPLY_PROP_VOLTAGE_NOW,
	POWER_SUPPLY_PROP_CURRENT_NOW, POWER_SUPPLY_PROP_CAPACITY,
};
static const enum power_supply_property input_props[] = {
	POWER_SUPPLY_PROP_PRESENT, POWER_SUPPLY_PROP_ONLINE,
};

static const struct power_supply_desc battery_desc = {
	.name = "battery", .type = POWER_SUPPLY_TYPE_BATTERY,
	.properties = battery_props, .num_properties = ARRAY_SIZE(battery_props),
	.get_property = battery_get,
};
static const struct power_supply_desc ac_desc = {
	.name = "ac", .type = POWER_SUPPLY_TYPE_MAINS,
	.properties = input_props, .num_properties = ARRAY_SIZE(input_props),
	.get_property = input_get,
};
static const struct power_supply_desc usb_desc = {
	.name = "usb", .type = POWER_SUPPLY_TYPE_USB,
	.properties = input_props, .num_properties = ARRAY_SIZE(input_props),
	.get_property = input_get,
};

static void monitor_poll(struct work_struct *work)
{
	struct monitor *m = container_of(to_delayed_work(work), struct monitor, poll);
	u8 state[2];
	int now;

	if (!regmap_bulk_read(m->map, AXP20X_PWR_INPUT_STATUS, state, 2)) {
		now = (state[0] & 0xf0) | ((state[1] & 0x60) << 8);
		if (now != m->previous) {
			m->previous = now;
			power_supply_changed(m->battery);
			power_supply_changed(m->ac);
			power_supply_changed(m->usb);
		}
	}
	queue_delayed_work(system_freezable_wq, &m->poll, 5 * HZ);
}

static int monitor_register(struct device *dev, struct regmap *map)
{
	struct power_supply_config cfg = {};
	struct monitor *m;
	unsigned int state;
	int ret, voltage;

	/* Health can interpret a missing first capacity sample as 0%. */
	ret = regmap_read(map, AXP20X_PWR_OP_MODE, &state);
	if (ret)
		return ret;
	if (state & BIT(5)) {
		ret = read_adc(map, 7, AXP20X_BATT_V_H, 4, &voltage);
		if (ret)
			return ret;
		if (!voltage)
			return -ENODATA;
	}

	m = devm_kzalloc(dev, sizeof(*m), GFP_KERNEL);
	if (!m)
		return -ENOMEM;
	m->map = map;
	m->previous = -1;
	cfg.drv_data = m;
	m->battery = devm_power_supply_register(dev, &battery_desc, &cfg);
	if (IS_ERR(m->battery))
		return PTR_ERR(m->battery);
	m->ac = devm_power_supply_register(dev, &ac_desc, &cfg);
	if (IS_ERR(m->ac))
		return PTR_ERR(m->ac);
	m->usb = devm_power_supply_register(dev, &usb_desc, &cfg);
	if (IS_ERR(m->usb))
		return PTR_ERR(m->usb);
	ret = devm_delayed_work_autocancel(dev, &m->poll, monitor_poll);
	if (!ret)
		queue_delayed_work(system_freezable_wq, &m->poll, HZ);
	return ret;
}
