// SPDX-License-Identifier: GPL-2.0-only
// QEMU-only VHCI setup. Only the transport and the UART clock are simulated.
#include "btrtl.h"

static int mid4x10_vhci_setup(struct hci_dev *hdev)
{
	struct btrtl_device_info *rtl;
	unsigned int speed;
	u32 encoding;
	bool flow;
	int ret;

	ret = vhci_setup(hdev);
	if (ret)
		return ret;
	rtl = btrtl_initialize(hdev, NULL);
	if (IS_ERR(rtl))
		return PTR_ERR(rtl);
	ret = btrtl_get_uart_settings(hdev, rtl, &speed, &encoding, &flow);
	if (!ret && (speed != 1500000 || !flow))
		ret = -EINVAL;
	if (!ret)
		ret = btrtl_download_firmware(hdev, rtl);
	btrtl_free(rtl);
	return ret;
}
