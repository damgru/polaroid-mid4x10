// SPDX-License-Identifier: GPL-2.0
// VM-only error-path test. No platform binding or entropy registration.
#include "vendor-read.h"

static int check_failure(struct rk_rng *rk, int expected)
{
	u32 output[8];
	int refs = atomic_read(&rk->dev->power.usage_count);
	int ret;

	memset(output, 0xa5, sizeof(output));
	ret = rk_rng_read(&rk->rng, output, sizeof(output), true);
	if (ret != expected || memchr_inv(output, 0xa5, sizeof(output)) ||
	    atomic_read(&rk->dev->power.usage_count) != refs)
		return -EINVAL;
	return 0;
}

static int __init test_faults(void)
{
	struct rk_rng_soc_data v1 = { .rk_rng_read = crypto_v1_read };
	struct rk_rng rk = { .soc_data = &v1 };
	static u32 registers[0x400 / sizeof(u32)];
	int ret, i;

	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;

	rk.mem = (void __iomem *)registers;
	rk.dev = root_device_register("mid4x10-rng-test");
	if (IS_ERR(rk.dev))
		return PTR_ERR(rk.dev);

	// Initial suspended state, runtime PM disabled. No register writes.
	ret = check_failure(&rk, -EACCES);
	if (ret || memchr_inv(registers, 0, sizeof(registers))) {
		ret = -EINVAL;
		goto out;
	}

	ret = pm_runtime_set_active(rk.dev);
	if (ret)
		goto out;
	pm_runtime_get_noresume(rk.dev);
	pm_runtime_enable(rk.dev);
	for (i = 0; i < 3; i++) {
		// In ordinary RAM the start bit never clears. Check each cleanup
		// write, including the upper-half write mask, before retrying.
		memset(registers, 0, sizeof(registers));
		ret = check_failure(&rk, -ETIMEDOUT);
		if (ret || registers[CRYPTO_V1_CTRL / 4] != BIT(24) ||
		    registers[CRYPTO_V1_TRNG_CTRL / 4] != (BIT(16) | 100)) {
			ret = -EINVAL;
			break;
		}
	}
	pm_runtime_disable(rk.dev);
	pm_runtime_put_noidle(rk.dev);
out:
	root_device_unregister(rk.dev);
	if (!ret)
		pr_info("MID4X10 RNG: PM refused, 3 timeouts, buffer untouched, PM balanced\n");
	return ret;
}
module_init(test_faults);
MODULE_DESCRIPTION("MID4X10 QEMU-only Rockchip RNG fault probe");
MODULE_LICENSE("GPL v2");
