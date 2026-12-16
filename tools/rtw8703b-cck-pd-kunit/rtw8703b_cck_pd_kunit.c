// SPDX-License-Identifier: GPL-2.0 OR BSD-3-Clause
/*
 * Runs rtw88's real CCK packet-detection path for the RTL8703B against a fake
 * register file: rtw_phy_cck_pd(), the chip ops of rtw8703b_hw_spec and
 * phy_set_param with the real BB table. tools/test-rtw8703b-cck-pd-kernel.sh
 * copies this into a mainline tree with patches 0018 to 0021 applied. It is
 * not part of the patch series.
 */
#include <kunit/device.h>
#include <kunit/test.h>
#include <linux/unaligned.h>
#include "main.h"
#include "hci.h"
#include "phy.h"
#include "reg.h"

/* The runner appends this to phy.c, because rtw_phy_cck_pd() is static. */
void rtw_phy_cck_pd_kunit(struct rtw_dev *rtwdev);

extern const struct rtw_chip_info rtw8703b_hw_spec;

static u8 fake_regs[0x10000];
static unsigned int pd_writes;

static u8 fake_read8(struct rtw_dev *rtwdev, u32 addr)
{
	return fake_regs[addr & 0xffff];
}

static u16 fake_read16(struct rtw_dev *rtwdev, u32 addr)
{
	return get_unaligned_le16(&fake_regs[addr & 0xffff]);
}

static u32 fake_read32(struct rtw_dev *rtwdev, u32 addr)
{
	return get_unaligned_le32(&fake_regs[addr & 0xffff]);
}

static void fake_write8(struct rtw_dev *rtwdev, u32 addr, u8 val)
{
	fake_regs[addr & 0xffff] = val;
	if (addr == REG_CCK_PD_TH)
		pd_writes++;
}

static void fake_write16(struct rtw_dev *rtwdev, u32 addr, u16 val)
{
	put_unaligned_le16(val, &fake_regs[addr & 0xffff]);
}

static void fake_write32(struct rtw_dev *rtwdev, u32 addr, u32 val)
{
	put_unaligned_le32(val, &fake_regs[addr & 0xffff]);
}

static const struct rtw_hci_ops fake_hci_ops = {
	.read8 = fake_read8,
	.read16 = fake_read16,
	.read32 = fake_read32,
	.write8 = fake_write8,
	.write16 = fake_write16,
	.write32 = fake_write32,
};

/* What rtw_power_on() does to the two things this test depends on. */
static void power_on(struct rtw_dev *rtwdev)
{
	memset(fake_regs, 0, sizeof(fake_regs));
	pd_writes = 0;
	rtwdev->chip->ops->phy_set_param(rtwdev);
}

static struct rtw_dev *fake_device(struct kunit *test)
{
	struct rtw_dev *rtwdev = kunit_kzalloc(test, sizeof(*rtwdev), GFP_KERNEL);

	KUNIT_ASSERT_NOT_NULL(test, rtwdev);
	rtwdev->dev = kunit_device_register(test, "rtw8703b-cck-pd");
	KUNIT_ASSERT_FALSE(test, IS_ERR(rtwdev->dev));
	rtwdev->chip = &rtw8703b_hw_spec;
	rtwdev->hci.ops = &fake_hci_ops;
	rtwdev->hal.rf_path_num = 1;
	rtwdev->hal.current_band_type = RTW_BAND_2G;
	power_on(rtwdev);
	return rtwdev;
}

static void step(struct rtw_dev *rtwdev, bool assoc, u8 rssi, u32 cck_fa)
{
	rtwdev->sta_cnt = assoc;
	rtwdev->dm_info.min_rssi = rssi;
	rtwdev->dm_info.cck_fa_cnt = cck_fa;
	rtw_phy_cck_pd_kunit(rtwdev);
}

struct policy_row {
	bool assoc;
	u8 rssi;
	u32 cck_fa;
	u8 start;
	u8 expected;
};

/* The table in kernel/mainline/experimental/README.md, at each band edge. */
static const struct policy_row policy[] = {
	{ true, 36, 0, CCK_PD_LV1, 0xcd },
	{ true, 35, 481, CCK_PD_LV1, 0xcd },
	{ true, 35, 255, CCK_PD_LV2, 0x83 },
	{ true, 21, 256, CCK_PD_LV1, 0x83 },
	{ true, 21, 256, CCK_PD_LV2, 0xcd },
	{ true, 21, 480, CCK_PD_LV1, 0x83 },
	{ true, 21, 480, CCK_PD_LV2, 0xcd },
	{ true, 20, 65535, CCK_PD_LV0, 0x83 },
	{ true, 8, 0, CCK_PD_LV2, 0x83 },
	{ true, 7, 65535, CCK_PD_LV1, 0x40 },
	{ false, 0, 1025, CCK_PD_LV0, 0x83 },
	{ false, 100, 511, CCK_PD_LV1, 0x40 },
	{ false, 0, 512, CCK_PD_LV1, 0x83 },
	{ false, 0, 512, CCK_PD_LV0, 0x40 },
	{ false, 0, 1024, CCK_PD_LV0, 0x40 },
};

static void check_policy(struct kunit *test, bool ext_lna)
{
	struct rtw_dev *rtwdev = fake_device(test);
	const struct rtw_chip_ops *ops = rtwdev->chip->ops;
	static const u8 values[] = { 0x40, 0x83, 0xcd };
	unsigned int i;

	rtwdev->efuse.ext_lna_2g = ext_lna;

	for (i = 0; i < ARRAY_SIZE(policy); i++) {
		const struct policy_row *row = &policy[i];
		unsigned int before;

		/* Leaving and re-entering the level restarts the average. */
		ops->cck_pd_set(rtwdev, row->start == CCK_PD_LV0 ? CCK_PD_LV1 : CCK_PD_LV0);
		ops->cck_pd_set(rtwdev, row->start);
		KUNIT_ASSERT_EQ(test, fake_regs[REG_CCK_PD_TH], values[row->start]);
		before = pd_writes;

		step(rtwdev, row->assoc, row->rssi, row->cck_fa);

		KUNIT_EXPECT_EQ_MSG(test, fake_regs[REG_CCK_PD_TH], row->expected, "row %u", i);
		KUNIT_EXPECT_EQ_MSG(test, pd_writes - before,
				    row->expected == values[row->start] ? 0U : 1U, "row %u", i);
	}
}

static void policy_through_chip_ops(struct kunit *test)
{
	check_policy(test, false);
}

/* rtl8723cs never assigns ExternalLNA_2G, so the efuse bit must change nothing. */
static void external_lna_changes_nothing(struct kunit *test)
{
	check_policy(test, true);
}

static void power_on_state(struct kunit *test)
{
	struct rtw_dev *rtwdev = fake_device(test);

	KUNIT_EXPECT_EQ(test, fake_regs[REG_CCK_PD_TH], 0x83);
	KUNIT_EXPECT_EQ(test, pd_writes, 0U);
	KUNIT_EXPECT_EQ(test, rtwdev->dm_info.cck_pd_lv[RTW_CHANNEL_WIDTH_20][RF_PATH_A],
			CCK_PD_LV1);
	KUNIT_EXPECT_EQ(test, rtwdev->dm_info.cck_fa_avg, 0U);
}

static void interface_restart(struct kunit *test)
{
	struct rtw_dev *rtwdev = fake_device(test);

	step(rtwdev, true, 36, 0);
	KUNIT_ASSERT_EQ(test, fake_regs[REG_CCK_PD_TH], 0xcd);

	/* rtw_core_start() repeats rtw_power_on() on every interface up. */
	power_on(rtwdev);
	KUNIT_EXPECT_EQ(test, fake_regs[REG_CCK_PD_TH], 0x83);
	KUNIT_EXPECT_EQ(test, rtwdev->dm_info.cck_fa_avg, 0U);

	step(rtwdev, true, 30, 400);
	KUNIT_EXPECT_EQ(test, rtwdev->dm_info.cck_fa_avg, 100U);
	step(rtwdev, true, 30, 800);
	KUNIT_EXPECT_EQ(test, rtwdev->dm_info.cck_fa_avg, 275U);
	KUNIT_EXPECT_EQ(test, fake_regs[REG_CCK_PD_TH], 0x83);
	KUNIT_EXPECT_EQ(test, pd_writes, 0U);

	/* A level left stale from before the restart would suppress this write. */
	step(rtwdev, true, 36, 0);
	KUNIT_EXPECT_EQ(test, fake_regs[REG_CCK_PD_TH], 0xcd);
	KUNIT_EXPECT_EQ(test, pd_writes, 1U);
}

static struct kunit_case rtw8703b_cck_pd_cases[] = {
	KUNIT_CASE(power_on_state),
	KUNIT_CASE(policy_through_chip_ops),
	KUNIT_CASE(external_lna_changes_nothing),
	KUNIT_CASE(interface_restart),
	{}
};

static struct kunit_suite rtw8703b_cck_pd_suite = {
	.name = "rtw8703b_cck_pd",
	.test_cases = rtw8703b_cck_pd_cases,
};
kunit_test_suite(rtw8703b_cck_pd_suite);
