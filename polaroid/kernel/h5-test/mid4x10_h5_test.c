// SPDX-License-Identifier: GPL-2.0-only
// Disposable QEMU peer for the Linux 7.3.9 Realtek H5 serdev client.
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/serdev.h>
#include <linux/string.h>

#include "h5_vq0.h"

struct h5_peer {
	enum { CLOSED, WAIT_SYNC, WAIT_CONFIG, VERIFIED, FAILED } state;
	struct h5_vq0 vq;
	bool download;
	bool no_flow;
	bool even;
	bool baud;
};

static int peer_open(struct serdev_controller *ctrl)
{
	struct h5_peer *peer = serdev_controller_get_drvdata(ctrl);

	*peer = (struct h5_peer){
		.state = WAIT_SYNC,
		.download = peer->download,
		.vq.rom = peer->vq.rom,
	};
	return 0;
}

static void peer_close(struct serdev_controller *ctrl)
{
	struct h5_peer *peer = serdev_controller_get_drvdata(ctrl);

	h5_vq0_close(&peer->vq);
	peer->state = CLOSED;
}

static void peer_flow(struct serdev_controller *ctrl, bool enable)
{
	struct h5_peer *peer = serdev_controller_get_drvdata(ctrl);

	peer->no_flow = !enable;
	peer->vq.flow = enable;
}

static int peer_parity(struct serdev_controller *ctrl, enum serdev_parity parity)
{
	struct h5_peer *peer = serdev_controller_get_drvdata(ctrl);

	peer->even = parity == SERDEV_PARITY_EVEN;
	return peer->even ? 0 : -EINVAL;
}

static unsigned int peer_baud(struct serdev_controller *ctrl, unsigned int speed)
{
	struct h5_peer *peer = serdev_controller_get_drvdata(ctrl);

	peer->baud = speed == 115200;
	peer->vq.fast_baud = peer->download && speed == 1500000;
	return peer->baud || peer->vq.fast_baud ? speed : 0;
}

/*
 * hci_uart_write_work offers one complete SLIP-framed skb at a time.
 * Accept all bytes, including timer retries, to avoid partial TX state.
 * The synchronous RX callback queues CONFIG on the same writer. There is
 * no peer work or timer to outlive the controller or its serdev client.
 */
static ssize_t peer_write(struct serdev_controller *ctrl, const u8 *buf, size_t len)
{
	static const u8 sync_req[] = { 0xc0, 0, 0x2f, 0, 0xd0, 1, 0x7e, 0xc0 };
	static const u8 sync_rsp[] = { 0xc0, 0, 0x2f, 0, 0xd0, 2, 0x7d, 0xc0 };
	/* Escaped header checksum 0xc0, window four, CRC requested. */
	static const u8 config[] = { 0xc0, 0, 0x3f, 0, 0xdb, 0xdc, 3, 0xfc, 0x14, 0xc0 };
	struct h5_peer *peer = serdev_controller_get_drvdata(ctrl);

	if (peer->download && peer->state == VERIFIED)
		return h5_vq0_write(ctrl, &peer->vq, buf, len);
	if (peer->state != WAIT_SYNC && peer->state != WAIT_CONFIG)
		return len;
	if (!peer->no_flow || !peer->even || !peer->baud)
		goto fail;

	if (len == sizeof(sync_req) && !memcmp(buf, sync_req, len)) {
		if (peer->state == WAIT_SYNC) {
			if (serdev_controller_receive_buf(ctrl, sync_rsp, sizeof(sync_rsp)) !=
			    sizeof(sync_rsp))
				goto fail;
			peer->state = WAIT_CONFIG;
		}
		return len;
	}

	if (peer->state != WAIT_CONFIG || len != sizeof(config) || memcmp(buf, config, len))
		goto fail;

	/* Only the opt-in ROM fixture replies to CONFIG and enters H5_ACTIVE. */
	peer->state = VERIFIED;
	pr_info("MID4X10: H5 SYNC and CONFIG verified\n");
	if (peer->download && !h5_vq0_start(ctrl, &peer->vq))
		goto fail;
	return len;

fail:
	peer->state = FAILED;
	dev_err(&ctrl->dev, "unexpected H5 startup sequence or serial settings\n");
	return len;
}

static const struct serdev_controller_ops peer_ops = {
	.open = peer_open,
	.close = peer_close,
	.set_flow_control = peer_flow,
	.set_parity = peer_parity,
	.set_baudrate = peer_baud,
	.write_buf = peer_write,
};

static int h5_test_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct device_node *node __free(device_node) = of_find_node_by_path("/h5-test");
	struct device_node *bt __free(device_node) = NULL;
	struct serdev_controller *ctrl;
	struct h5_peer *peer;
	int ret;

	if (!node || node != dev->of_node || of_get_available_child_count(node) != 1)
		return -ENODEV;

	bt = of_get_next_available_child(node, NULL);
	if (!bt || !of_node_name_eq(bt, "bluetooth") ||
	    of_property_count_strings(bt, "compatible") != 1 ||
	    !of_device_is_compatible(bt, "realtek,rtl8723bs-bt") ||
	    of_property_present(bt, "enable-gpios") || of_property_present(bt, "enable-gpio") ||
	    of_property_present(bt, "device-wake-gpios") || of_property_present(bt, "device-wake-gpio"))
		return -EINVAL;

	ctrl = serdev_controller_alloc(dev, dev, sizeof(struct h5_peer));
	if (!ctrl)
		return -ENOMEM;
	peer = serdev_controller_get_drvdata(ctrl);
	peer->download = of_property_read_bool(node, "polaroid,emulate-vq0");
	peer->vq.rom = of_property_read_bool(node, "polaroid,rom1");
	if (peer->vq.rom && !peer->download) {
		serdev_controller_put(ctrl);
		return -EINVAL;
	}
	ctrl->ops = &peer_ops;
	ret = serdev_controller_add(ctrl);
	if (ret) {
		serdev_controller_put(ctrl);
		return ret;
	}
	platform_set_drvdata(pdev, ctrl);
	return 0;
}

static void h5_test_remove(struct platform_device *pdev)
{
	struct serdev_controller *ctrl = platform_get_drvdata(pdev);

	serdev_controller_remove(ctrl);
	serdev_controller_put(ctrl);
}

static const struct of_device_id h5_test_match[] = {
	{ .compatible = "polaroid,mid4x10-h5-test" },
	{}
};
MODULE_DEVICE_TABLE(of, h5_test_match);

static struct platform_driver h5_test_driver = {
	.probe = h5_test_probe,
	.remove = h5_test_remove,
	.driver = {
		.name = "mid4x10-h5-test",
		.of_match_table = h5_test_match,
		.suppress_bind_attrs = true,
	},
};

static int __init h5_test_init(void)
{
	if (!of_machine_is_compatible("linux,dummy-virt"))
		return -ENODEV;
	return platform_driver_register(&h5_test_driver);
}
module_init(h5_test_init);

/* Remain registered until the disposable guest shuts down. */
MODULE_DESCRIPTION("QEMU-only RTL8723BS H5 SYNC and CONFIG peer");
MODULE_LICENSE("GPL");
