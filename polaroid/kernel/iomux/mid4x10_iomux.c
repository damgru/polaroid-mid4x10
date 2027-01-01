// SPDX-License-Identifier: GPL-2.0-only
/* Read once, without requesting pins or changing any mux or pull. */
#include <linux/mfd/syscon.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/regmap.h>

static bool irq_pins;
module_param(irq_pins, bool, 0);

static char sample[64] = "MIDB147PCE51: IOMUX unavailable";

static int sample_get(char *buf, const struct kernel_param *kp)
{
	return sysfs_emit(buf, "%s\n", sample);
}

static const struct kernel_param_ops sample_ops = {
	.get = sample_get,
};
module_param_cb(snapshot, &sample_ops, NULL, 0444);

static int __init mid4x10_iomux_init(void)
{
	struct regmap *grf;
	unsigned int a0, d0, a1, b1;

	/* The generic virt smoke test has no RK3126 GRF. */
	if (!of_machine_is_compatible("polaroid,midb147pce51"))
		return 0;
	grf = syscon_regmap_lookup_by_compatible("rockchip,rk3128-grf");
	if (IS_ERR(grf))
		return 0;

	if (irq_pins) {
		unsigned int b2, b3, pull2, pull3;

		/* RK3128 pinctrl layout. GPIO2_B1 (AXP192) and GPIO3_B3
		 * (HYM8563) have two mux bits and one pull-disable bit.
		 */
		if (regmap_read(grf, 0xcc, &b2) || regmap_read(grf, 0xdc, &b3) ||
		    regmap_read(grf, 0x128, &pull2) || regmap_read(grf, 0x130, &pull3))
			return 0;
		snprintf(sample, sizeof(sample),
			 "MIDB147PCE51: IOMUX PMIC=%x,%x RTC=%x,%x",
			 (b2 >> 2) & 3, (pull2 >> 9) & 1,
			 (b3 >> 6) & 3, (pull3 >> 11) & 1);
		return 0;
	}

	if (regmap_read(grf, 0xa8, &a0) || regmap_read(grf, 0xb4, &d0) ||
	    regmap_read(grf, 0xb8, &a1) || regmap_read(grf, 0xbc, &b1))
		return 0;

	/* Two bits per pin. CMD A3, speaker D6, CLK A0, data A1/2/4/5,
	 * UART1 B0..3. Do not export the other pins on these banks.
	 */
	snprintf(sample, sizeof(sample),
		 "MIDB147PCE51: IOMUX CMD=%x SPK=%x SD=%04x BT=%04x",
		 (a0 >> 6) & 3, (d0 >> 12) & 3, a1 & 0x0f3f, b1 & 0xff);
	return 0;
}
module_init(mid4x10_iomux_init);
MODULE_DESCRIPTION("MID4X10 read-only radio or wake pin sample");
MODULE_LICENSE("GPL");
