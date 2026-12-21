// SPDX-License-Identifier: GPL-2.0
// Diskless QEMU only. No platform binding or real Rockchip addresses.
#include "vendor-read.h"
#include <linux/cred.h>

static struct rk_rng_soc_data v1 = { .rk_rng_read = crypto_v1_read };
static struct rk_rng guest = { .soc_data = &v1 };

static int guest_read(struct hwrng *rng, void *data, size_t max, bool wait)
{
	int ret;

	if (!max || max % RK_MAX_RNG_BYTE)
		return -EINVAL;
	ret = rk_rng_read(rng, data, max, wait);
	if (ret > 0 && uid_eq(current_euid(), KUIDT_INIT(1092)) &&
	    !strcmp(current->comm, "prng_seeder"))
		pr_info("MID4X10 RNG: seeder read %d bytes via Crypto v1\n", ret);
	return ret;
}

static int __init guest_init(void)
{
	int ret;
	u32 base;

	if (!of_machine_is_compatible("linux,dummy-virt") ||
	    of_property_read_u32(of_chosen, "mid4x10,virtual-crypto-v1", &base) ||
	    base != 0x0b000000)
		return -ENODEV;
	guest.dev = root_device_register("mid4x10-virtual-rng");
	if (IS_ERR(guest.dev))
		return PTR_ERR(guest.dev);
	guest.mem = devm_ioremap(guest.dev, base, SZ_4K);
	if (!guest.mem || readl(guest.mem) != 0x4d524e47) {
		ret = -ENODEV;
		goto out;
	}
	ret = pm_runtime_set_active(guest.dev);
	if (ret)
		goto out;
	pm_runtime_get_noresume(guest.dev);
	pm_runtime_enable(guest.dev);
	guest.rng.name = "mid4x10-virtual";
	guest.rng.read = guest_read;
	guest.rng.quality = 1;
	ret = devm_hwrng_register(guest.dev, &guest.rng);
	if (!ret)
		return 0;
	pm_runtime_disable(guest.dev);
	pm_runtime_put_noidle(guest.dev);
out:
	root_device_unregister(guest.dev);
	return ret;
}
module_init(guest_init);
MODULE_DESCRIPTION("MID4X10 QEMU-only Crypto v1 guest transport");
MODULE_LICENSE("GPL v2");
