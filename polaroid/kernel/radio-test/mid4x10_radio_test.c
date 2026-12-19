// SPDX-License-Identifier: GPL-2.0-only
// QEMU only. Exercise the firmware loader before and after Android mounts system.
#include <linux/crc32.h>
#include <linux/firmware.h>
#include <linux/module.h>
#include <linux/of.h>
#include <net/cfg80211.h>

#if !IS_ENABLED(CONFIG_CFG80211_REQUIRE_SIGNED_REGDB) || !IS_ENABLED(CONFIG_CFG80211_USE_KERNEL_REGDB_KEYS)
#error "The Polaroid radio test requires signed regulatory data and kernel keys"
#endif

static int read_images(bool touch)
{
	static const struct {
		const char *path;
		size_t size;
		u32 crc;
	} images[] = {
		{ "rtlwifi/rtl8723bs_nic.bin", 32108, 0x1045c374 },
		{ "rtl_bt/rtl8723bs_fw.bin", 46236, 0x5cfa0474 },
		{ "rtl_bt/rtl8723bs_config.bin", 67, 0xf02cd4c3 },
		{ "silead/midb147pce51.fw", 39072, 0xd3b8802b },
	};
	const struct firmware *fw;
	unsigned int i;
	int ret;

	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;

	for (i = 0; i < ARRAY_SIZE(images); i++) {
		/* The optional touchscreen image is last. */
		if (!touch && i == ARRAY_SIZE(images) - 1)
			break;
		ret = request_firmware(&fw, images[i].path, NULL);
		if (ret)
			return ret;
		if (fw->size != images[i].size ||
		    (crc32_le(~0U, fw->data, fw->size) ^ ~0U) != images[i].crc)
			ret = -EBADMSG;
		release_firmware(fw);
		if (ret)
			return ret;
	}
	return 0;
}

/* Trigger only from the QEMU guest vendor rc after coldboot. */
static int reload(const char *value, const struct kernel_param *param)
{
	bool touch;
	int ret;

	if (kstrtobool(value, &touch))
		return -EINVAL;
	ret = read_images(touch);
	if (ret)
		return ret;
	pr_info("MID4X10: vendor firmware readback passed (%u files)\n", touch ? 4U : 3U);
	return 0;
}

static const struct kernel_param_ops reload_ops = { .set = reload };
module_param_cb(reload, &reload_ops, NULL, 0200);

static int __init test_radio(void)
{
	struct ieee80211_reg_rule rule = {};
	int ret = read_images(false);

	if (ret)
		return ret;
	/* Database lookup only. Do not select a region or tune any radio. */
	ret = reg_query_regdb_wmm("PL", 5180, &rule);
	if (ret || !rule.has_wmm)
		return ret ?: -ENODATA;
	pr_info("MID4X10: cfg80211 regulatory database lookup passed\n");
	pr_info("MID4X10: RTL8723BS NIC and VQ0 firmware readback passed\n");
	return 0;
}
module_init(test_radio);
MODULE_DESCRIPTION("QEMU early RTL8723BS firmware availability test");
MODULE_LICENSE("GPL");
