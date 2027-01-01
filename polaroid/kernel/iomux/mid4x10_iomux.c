// SPDX-License-Identifier: GPL-2.0-only
/* Read once, without requesting pins or changing any mux or pull. */
#include <linux/mfd/syscon.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/regmap.h>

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
	if (IS_ERR(grf) ||
	    regmap_read(grf, 0xa8, &a0) || regmap_read(grf, 0xb4, &d0) ||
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
MODULE_DESCRIPTION("MID4X10 read-only SDIO, speaker and UART1 mux sample");
MODULE_LICENSE("GPL");
