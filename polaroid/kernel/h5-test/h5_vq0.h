/* SPDX-License-Identifier: GPL-2.0-only */
/* Optional QEMU RTL8723BS peer. Compare the download, never execute it. */
#ifndef MID4X10_H5_VQ0_H
#define MID4X10_H5_VQ0_H

#include <linux/crc32.h>
#include <linux/firmware.h>
#include <linux/of.h>
#include <linux/serdev.h>
#include <linux/slab.h>
#include <linux/unaligned.h>
#include "../../ram/hci_vm/controller.h"

#define VQ0_FRAGMENT 252U

struct h5_vq0 {
	enum {
		VQ0_IDENT, VQ0_VERSION, VQ0_ROM, VQ0_PROJECT, VQ0_BAUD,
		VQ0_DOWNLOAD, VQ0_READBACK, VQ0_RESET, VQ0_READY, VQ0_FAILED
	} phase;
	bool fast_baud, flow;
	bool acl_armed, framework;
	struct controller hci;
	u8 seq;
	unsigned int rom, index, bytes, fragments;
	u32 uart;
	u8 *expected;
};

static void h5_vq0_close(struct h5_vq0 *vq)
{
	kvfree(vq->expected);
	vq->expected = NULL;
	vq->phase = VQ0_FAILED;
}

/* Independently select the EPATCH entry for this ROM, as in rtl_vq0.py.
 * Pin both private files to the same size and CRC as mid4x10_radio_test.
 */
static bool vq0_reference(struct device *dev, struct h5_vq0 *vq)
{
	const struct firmware *fw = NULL, *cfg = NULL;
	size_t pos, offset, size;
	bool ok = false;

	if (request_firmware(&fw, "rtl_bt/rtl8723bs_fw.bin", dev) ||
	    request_firmware(&cfg, "rtl_bt/rtl8723bs_config.bin", dev))
		goto out;
	if (fw->size != 46236 || cfg->size != 67 ||
	    (crc32_le(~0U, fw->data, fw->size) ^ ~0U) != 0x5cfa0474 ||
	    (crc32_le(~0U, cfg->data, cfg->size) ^ ~0U) != 0xf02cd4c3)
		goto out;

	if (vq->rom > 1 || get_unaligned_le16(fw->data + 12) != 2 ||
	    get_unaligned_le16(fw->data + 14) != 1 ||
	    get_unaligned_le16(fw->data + 16) != 2)
		goto out;
	vq->bytes = vq->rom ? 24087 : 22071;
	vq->fragments = DIV_ROUND_UP(vq->bytes, VQ0_FRAGMENT);
	size = get_unaligned_le16(fw->data + 18 + 2 * vq->rom);
	offset = get_unaligned_le32(fw->data + 22 + 4 * vq->rom);
	if (size != vq->bytes - cfg->size || offset < 30 || offset > fw->size - 8 - size)
		goto out;

	/* Find UART settings in the config TLVs for the vendor baud command. */
	if (get_unaligned_le16(cfg->data + 4) != cfg->size - 6)
		goto out;
	for (pos = 6; pos < cfg->size; ) {
		const u8 *entry = cfg->data + pos;

		if (cfg->size - pos < 3 || entry[2] > cfg->size - pos - 3)
			goto out;
		if (get_unaligned_le16(entry) == 0x0c) {
			if (entry[2] < 13 || !(entry[3 + 12] & BIT(2)))
				goto out;
			vq->uart = get_unaligned_le32(entry + 3);
		}
		pos += 3 + entry[2];
	}
	if (!vq->uart)
		goto out;

	vq->expected = kvmalloc(vq->bytes, GFP_KERNEL);
	if (!vq->expected)
		goto out;
	memcpy(vq->expected, fw->data + offset, size - 4);
	memcpy(vq->expected + size - 4, fw->data + 8, 4);
	memcpy(vq->expected + size, cfg->data, cfg->size);
	ok = true;
out:
	release_firmware(cfg);
	release_firmware(fw);
	return ok;
}

/* The HCI serdev writer submits a complete frame. CONFIG negotiates
 * one outstanding reliable packet, no CRC. Reject noncanonical escapes.
 */
static int vq0_unframe(const u8 *buf, size_t len, u8 *pkt, size_t capacity)
{
	size_t i, n = 0;

	if (len < 6 || buf[0] != 0xc0 || buf[len - 1] != 0xc0)
		return -EINVAL;
	for (i = 1; i < len - 1; i++) {
		u8 c = buf[i];

		if (n == capacity || c == 0xc0)
			return -EINVAL;
		if (c == 0xdb) {
			if (++i == len - 1 || (buf[i] != 0xdc && buf[i] != 0xdd))
				return -EINVAL;
			c = buf[i] == 0xdc ? 0xc0 : 0xdb;
		}
		pkt[n++] = c;
	}
	if (n < 4 || (u8)(pkt[0] + pkt[1] + pkt[2] + pkt[3]) != 0xff ||
	    (get_unaligned_le16(pkt + 1) >> 4) != n - 4)
		return -EINVAL;
	return n;
}

/* Synchronous RX from hci_uart_write_work. The client queues its next
 * command or ACK on that same writer. No separate RX work survives close.
 */
static bool vq0_reply(struct serdev_controller *ctrl, u8 *pkt, size_t len)
{
	u8 wire[2 * (4 + 6 + 248) + 2];
	size_t n = 0, i;

	if (len > (sizeof(wire) - 2) / 2)
		return false;
	pkt[3] = ~(pkt[0] + pkt[1] + pkt[2]);
	wire[n++] = 0xc0;
	for (i = 0; i < len; i++) {
		if (pkt[i] == 0xc0 || pkt[i] == 0xdb) {
			wire[n++] = 0xdb;
			wire[n++] = pkt[i] == 0xc0 ? 0xdc : 0xdd;
		} else {
			wire[n++] = pkt[i];
		}
	}
	wire[n++] = 0xc0;
	return serdev_controller_receive_buf(ctrl, wire, n) == n;
}

static bool h5_vq0_start(struct serdev_controller *ctrl, struct h5_vq0 *vq)
{
	u8 config[] = { 0, 0x3f, 0, 0, 0x04, 0x7b, 1 };

	if (!of_machine_is_compatible("linux,dummy-virt") ||
	    !vq0_reference(&ctrl->dev, vq) || !vq0_reply(ctrl, config, sizeof(config))) {
		h5_vq0_close(vq);
		return false;
	}
	return true;
}

static bool vq0_fragment(struct h5_vq0 *vq, const u8 *args, u8 len)
{
	unsigned int pos = vq->index * VQ0_FRAGMENT;
	bool last = vq->index == vq->fragments - 1;
	unsigned int bytes = last ? vq->bytes - pos : VQ0_FRAGMENT;

	if (!vq->fast_baud || !vq->flow || !vq->expected || vq->index >= vq->fragments ||
	    len != bytes + 1 || args[0] != (vq->index | (last ? 0x80 : 0)) ||
	    memcmp(args + 1, vq->expected + pos, bytes))
		return false;
	vq->index++;
	if (last) {
		kvfree(vq->expected);
		vq->expected = NULL;
		vq->phase = VQ0_READBACK;
	}
	return true;
}

/* Standard post-download initialization, matching ram/vhci_peer.h.
 * Return the number of zero-initialized response bytes after status.
 */
static int vq0_standard(u16 opcode, u8 *out)
{
	switch (opcode) {
	case 0x1001:
		out[0] = out[3] = 1;
		return 8;
	case 0x1003:
		return 8;
	case 0x1005:
		out[0] = 64;
		out[3] = 4;
		return 7;
	case 0x1009:
		out[0] = 1;
		out[5] = 2;
		return 6;
	case 0x0c14:
		return 248;
	case 0x0c23:
		return 3;
	case 0x0c25:
		return 2;
	case 0x0c38:
		out[0] = 1;
		return 1;
	case 0x0c39:
		out[0] = 1;
		out[1] = 0x33;
		out[2] = 0x8b;
		out[3] = 0x9e;
		return 4;
	case 0x0c03:
	case 0x0c05:
	case 0x0c16:
	case 0x0c18:
	case 0x0c1a:
	case 0x0c2f:
		return 0;
	default:
		return -EINVAL;
	}
}

static int vq0_command(struct h5_vq0 *vq, u16 opcode, const u8 *args, u8 len, u8 *out)
{
	static const u8 subver[] = { 0x10, 0x38, 0x04, 0x28, 0x80 };
	static const u8 project[] = { 0x10, 0xa4, 0xad, 0x00, 0xb0 };

	switch (vq->phase) {
	case VQ0_IDENT:
		if (opcode != 0xfc61 || len != sizeof(subver) || memcmp(args, subver, len))
			break;
		put_unaligned_le16(0x8723, out);
		vq->phase = VQ0_VERSION;
		return 2;
	case VQ0_VERSION:
		if (opcode != 0x1001 || len)
			break;
		out[0] = out[3] = 6;
		out[1] = 0x0b;
		out[4] = 0x5d;
		put_unaligned_le16(0x8723, out + 6);
		vq->phase = VQ0_ROM;
		return 8;
	case VQ0_ROM:
		if (opcode != 0xfc6d || len)
			break;
		out[0] = vq->rom;
		vq->phase = VQ0_PROJECT;
		return 1;
	case VQ0_PROJECT:
		if (opcode != 0xfc61 || len != sizeof(project) || memcmp(args, project, len))
			break;
		vq->phase = VQ0_BAUD;
		return 2;
	case VQ0_BAUD:
		if (opcode != 0xfc17 || len != 4 || get_unaligned_le32(args) != vq->uart)
			break;
		vq->phase = VQ0_DOWNLOAD;
		return 0;
	case VQ0_DOWNLOAD:
		if (opcode != 0xfc20 || !vq0_fragment(vq, args, len))
			break;
		out[0] = args[0];
		return 1;
	case VQ0_READBACK:
		if (opcode != 0x1001 || len)
			break;
		vq->phase = VQ0_RESET;
		return vq0_standard(opcode, out);
	case VQ0_RESET:
		if (opcode != 0x0c03 || len)
			break;
		vq->phase = VQ0_READY;
		return 0;
	case VQ0_READY:
		return vq0_standard(opcode, out);
	default:
		break;
	}
	return -EINVAL;
}

/* Each reliable command or ACL gets one reliable reply, so the two
 * three-bit counters advance together even when wrapping from 7 to 0.
 */
static bool vq0_reliable(struct serdev_controller *ctrl, struct h5_vq0 *vq,
			 u8 *pkt, size_t len)
{
	pkt[0] = 0x80 | vq->seq;
	vq->seq = (vq->seq + 1) & 7;
	pkt[0] |= vq->seq << 3;
	return vq0_reply(ctrl, pkt, len);
}

static ssize_t h5_vq0_write(struct serdev_controller *ctrl, struct h5_vq0 *vq,
			    const u8 *buf, size_t len)
{
	/* Exact synthetic HCI ACL packet from ram/hci_vm/probe.cpp. */
	static const u8 acl[] = { 1, 0x20, 8, 0, 4, 0, 0x40, 0, 0, 0x55, 0xaa, 0xff };
	u8 pkt[4 + 3 + 255], rsp[3 + 258] = {};
	bool reset = vq->phase == VQ0_RESET;
	int n, extra;
	u16 opcode = 0;

	if (vq->phase == VQ0_FAILED)
		return len;
	n = vq0_unframe(buf, len, pkt, sizeof(pkt));
	if (n < 0)
		goto fail;
	/* A CONFIG retry may have queued while request_firmware slept. */
	if (vq->phase == VQ0_IDENT && n == 7 && pkt[0] == 0 && pkt[1] == 0x3f &&
	    pkt[4] == 3 && pkt[5] == 0xfc && pkt[6] == 0x14)
		return len;
	if (n == 4 && pkt[1] == 0 && pkt[0] == vq->seq << 3)
		return len;

	if (n < 7 || pkt[0] != (0x80 | vq->seq << 3 | vq->seq))
		goto fail;
	if ((pkt[1] & 15) == 2) {
		if (vq->phase != VQ0_READY || !vq->acl_armed ||
		    n != 4 + sizeof(acl) || memcmp(pkt + 4, acl, sizeof(acl)))
			goto fail;
		vq->acl_armed = false;
		/* Preserve type, length and payload. Replace sequence, ACK and checksum. */
		if (!vq0_reliable(ctrl, vq, pkt, n))
			goto fail;
		vq->framework = true;
		pr_info("MID4X10: H5 Android reset and ACL echo verified\n");
		return len;
	}
	if ((pkt[1] & 15) != 1 || n != 7 + pkt[6])
		goto fail;
	opcode = get_unaligned_le16(pkt + 4);
	/* Only switch to the full virtual peer after the exact Binder probe.
	 * Reuse the validated H5 checksum byte for the H4 packet type.
	 * An H4 event starts three bytes into rsp. Its type is replaced by
	 * the H5 checksum when the reply is framed.
	 */
	if (vq->framework && vq->phase == VQ0_READY) {
		size_t bytes;

		pkt[3] = 1;
		bytes = respond(&vq->hci, pkt + 3, n - 3, rsp + 3);
		if (bytes < 7 || bytes > 255 || rsp[3] != 4)
			goto fail;
		put_unaligned_le16(((bytes - 1) << 4) | 4, rsp + 1);
		if (!vq0_reliable(ctrl, vq, rsp, bytes + 3))
			goto fail;
		if (opcode == 0x0c01 && !rsp[9])
			pr_info("MID4X10: H5 framework event mask accepted\n");
		return len;
	}
	extra = vq0_command(vq, opcode, pkt + 7, pkt[6], rsp + 10);
	if (extra < 0)
		goto fail;

	put_unaligned_le16(((6 + extra) << 4) | 4, rsp + 1);
	rsp[4] = 0x0e;
	rsp[5] = 4 + extra;
	rsp[6] = 1;
	put_unaligned_le16(opcode, rsp + 7);
	if (!vq0_reliable(ctrl, vq, rsp, 10 + extra))
		goto fail;
	/* The firmware setup reset never arms the echo. Require a later
	 * zero-parameter reset immediately before ACL, ignoring H5 ACKs.
	 */
	vq->acl_armed = !reset && vq->phase == VQ0_READY && opcode == 0x0c03 && !pkt[6];
	if (reset)
		pr_info("MID4X10: H5 VQ0 ROM %u verified (%u fragments, %u bytes), HCI reset observed\n",
			vq->rom, vq->index, vq->bytes);
	return len;

fail:
	dev_err(&ctrl->dev, "VQ0 mismatch phase=%u fragment=%u opcode=%04x\n",
		vq->phase, vq->index, opcode);
	h5_vq0_close(vq);
	return len;
}

#endif
