// SPDX-License-Identifier: GPL-2.0-only
// Host-side MMIO replay. No register access or image DMA on a device.
#include <assert.h>
#include <errno.h>
#include <linux/media-bus-format.h>
#include <linux/videodev2.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint32_t u32;
typedef uint16_t u16;
typedef int irqreturn_t;
#define BIT(x) (1U << (x))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define __maybe_unused
#define WARN_ON_ONCE(x) (x)
#define WARN_ON(x) assert(!(x))
#define dev_dbg(...) ((void)0)
#define v4l2_err(dev, ...) ((void)fprintf(stderr, __VA_ARGS__))
#include "bus.inc"
#include "rkcif-regs.h"

enum { IRQ_NONE, IRQ_HANDLED };
enum { RKCIF_FMT_TYPE_YUV, RKCIF_FMT_TYPE_RAW };
enum { RKCIF_DVP = 0, RKCIF_ID0 = 0, RKCIF_PLANE_Y = 0, RKCIF_PLANE_UV = 1 };
enum { V4L2_MBUS_PARALLEL = 1 };
struct rkcif_input_fmt { u32 mbus_code, dvp_fmt_val, fmt_type, field; };
struct rkcif_output_fmt { u32 fourcc, dvp_fmt_val, cplanes; };
struct rkcif_dvp_match_data {
	const struct rkcif_input_fmt *in_fmts;
	const struct rkcif_output_fmt *out_fmts;
	unsigned int in_fmts_num, out_fmts_num;
	bool has_scaler;
	unsigned int regs[RKCIF_DVP_REGISTER_MAX];
};
struct rkcif_match_data {
	const char *const *clks;
	unsigned int clks_num;
	const struct rkcif_dvp_match_data *dvp;
};
struct v4l2_mbus_config_parallel { u32 bus_width, data_shift, flags; };
struct v4l2_mbus_framefmt { u32 code; };
struct v4l2_subdev_state { struct v4l2_mbus_framefmt fmt; };
struct rkcif_buffer { bool is_dummy; u32 buff_addr[2]; };
struct rkcif_stream {
	struct rkcif_device *rkcif;
	struct rkcif_interface *interface;
	struct v4l2_pix_format_mplane pix;
	const struct rkcif_output_fmt *out_fmts;
	unsigned int out_fmts_num, frame_phase;
	struct rkcif_buffer *buffers[2];
	struct { struct rkcif_buffer buffer; } dummy;
	void (*queue_buffer)(struct rkcif_stream *, unsigned int);
	bool stopping;
};
struct rkcif_interface {
	struct v4l2_subdev_state sd;
	const struct rkcif_input_fmt *in_fmts;
	unsigned int in_fmts_num;
	struct {
		int bus_type;
		struct { struct v4l2_mbus_config_parallel parallel; } bus;
	} vep;
	struct rkcif_stream streams[1];
};
struct clk_bulk_data { int *clk; };
struct rkcif_device {
	struct clk_bulk_data clks[3];
	int clks_num;
	const struct rkcif_match_data *match_data;
	struct rkcif_interface interfaces[1];
	unsigned char *base_addr;
};
struct device { struct rkcif_device *data; };

#define dev_get_drvdata(dev) ((dev)->data)
#define v4l2_subdev_lock_and_get_active_state(sd) (sd)
#define v4l2_subdev_state_get_format(s, pad, id) (&(s)->fmt)
#define v4l2_subdev_unlock_state(s) ((void)(s))
#define wake_up(wq) (++wakes)
static unsigned int wakes, writes, completed;
static struct rkcif_buffer *replacement, *last;
static u32 regs[0x70 / 4];
#define REG(offset) regs[(offset) / 4]
static unsigned int offset(unsigned char *p)
{
	unsigned int off = p - (unsigned char *)regs;

	assert(off < sizeof(regs) && !(off & 3));
	return off;
}
static void writel(u32 value, unsigned char *p)
{
	unsigned int off = offset(p);

	writes++;
	if (off == 0x08)
		REG(off) &= ~value;
	else
		REG(off) = value;
}
static u32 readl(unsigned char *p) { return REG(offset(p)); }
static void rkcif_stream_complete_buffer(struct rkcif_stream *s, struct rkcif_buffer *b)
{
	completed++;
	last = b;
}
static struct rkcif_buffer *rkcif_stream_pop_buffer(struct rkcif_stream *s)
{
	struct rkcif_buffer *next = replacement;

	replacement = NULL;
	return next;
}
static int pclk, phase_error, phases, enables;
#define dev_err(...) ((void)0)
static int clk_set_phase(int *clock, int phase)
{
	assert(clock == &pclk && phase == 0);
	phases++;
	return phase_error;
}
static int clk_bulk_prepare_enable(int count, struct clk_bulk_data *clks)
{
	assert(count == 3 && clks[2].clk == &pclk);
	enables++;
	return 0;
}
#include "capture.inc"

static struct rkcif_device cif;
static struct device dev = { &cif };
static struct rkcif_interface *in = &cif.interfaces[0];
static struct rkcif_stream *s = &cif.interfaces[0].streams[0];

static void setup(void)
{
	const struct rkcif_dvp_match_data *data = rk3126_cif_match_data.dvp;

	memset(&cif, 0, sizeof(cif));
	memset(regs, 0, sizeof(regs));
	writes = 0;
	cif.base_addr = (unsigned char *)regs;
	cif.match_data = &rk3126_cif_match_data;
	in->sd.fmt.code = MEDIA_BUS_FMT_YUYV8_2X8;
	in->vep.bus_type = V4L2_MBUS_PARALLEL;
	in->vep.bus.parallel.bus_width = 8;
	in->vep.bus.parallel.flags = V4L2_MBUS_HSYNC_ACTIVE_HIGH |
		V4L2_MBUS_VSYNC_ACTIVE_HIGH | V4L2_MBUS_PCLK_SAMPLE_RISING;
	in->in_fmts = data->in_fmts;
	in->in_fmts_num = data->in_fmts_num;
	s->interface = in;
	s->rkcif = &cif;
	s->pix.width = 640;
	s->pix.height = 480;
	s->pix.pixelformat = V4L2_PIX_FMT_NV12M;
	s->pix.num_planes = 2;
	s->out_fmts = data->out_fmts;
	s->out_fmts_num = data->out_fmts_num;
	s->queue_buffer = rkcif_dvp_queue_buffer;
}

static void format_checks(void)
{
	for (unsigned int i = 0; i < 8; i++) {
		setup();
		in->vep.bus.parallel.flags = V4L2_MBUS_PCLK_SAMPLE_RISING |
			(i & 1 ? V4L2_MBUS_VSYNC_ACTIVE_HIGH : V4L2_MBUS_VSYNC_ACTIVE_LOW) |
			(i & 2 ? V4L2_MBUS_HSYNC_ACTIVE_LOW : V4L2_MBUS_HSYNC_ACTIVE_HIGH);
		if (!(i & 4))
			s->pix.pixelformat = V4L2_PIX_FMT_NV16M;
		assert(rkcif_dvp_start_streaming(s) == 0);
		assert(REG(0x0c) == (0x60 | (i & 3) | ((i & 4) << 14)));
		assert(REG(0x24) == 640 && REG(0x28) == 0x01e00280);
		assert(REG(0x48) == 0x10 && REG(0x60) == 3);
		assert(REG(0x04) == 0x201 && REG(0) == 0xf003);
		rkcif_dvp_set_crop(s, 4, 2);
		assert(REG(0x44) == 0x20004 && REG(0) == 0xf003);
	}
	for (unsigned int i = 0; i < 9; i++) {
		setup();
		switch (i) {
		case 0: in->vep.bus_type = 0; break;
		case 1: in->vep.bus.parallel.bus_width = 16; break;
		case 2: in->vep.bus.parallel.data_shift = 1; break;
		case 3: in->vep.bus.parallel.flags = V4L2_MBUS_PCLK_SAMPLE_FALLING; break;
		case 4: in->vep.bus.parallel.flags |= V4L2_MBUS_PCLK_SAMPLE_DUALEDGE; break;
		case 5: s->pix.num_planes = 1; break;
		case 6: s->pix.width++; break;
		case 7: s->pix.height++; break;
		case 8: in->sd.fmt.code = MEDIA_BUS_FMT_UYVY8_2X8; break;
		}
		assert(rkcif_dvp_start_streaming(s) == -EINVAL && writes == 0);
	}
}

static void irq_checks(void)
{
	struct rkcif_buffer a = { .buff_addr = { 0x1000, 0x2000 } };
	struct rkcif_buffer b = { .buff_addr = { 0x3000, 0x4000 } };
	struct rkcif_buffer c = { .buff_addr = { 0x5000, 0x6000 } };

	setup();
	s->buffers[0] = &a;
	s->buffers[1] = &b;
	s->dummy.buffer.buff_addr[0] = 0x7000;
	s->dummy.buffer.buff_addr[1] = 0x8000;
	s->queue_buffer(s, 0);
	s->queue_buffer(s, 1);
	assert(rkcif_dvp_start_streaming(s) == 0);
	assert(REG(0x14) == 0x1000 && REG(0x18) == 0x2000);
	assert(REG(0x1c) == 0x3000 && REG(0x20) == 0x4000);
	assert(rkcif_dvp_isr(0, &dev) == IRQ_NONE);
	REG(0x08) = 0x200;
	assert(rkcif_dvp_isr(0, &dev) == IRQ_HANDLED && !REG(0x08) && !completed);
	REG(0x68) = 480;
	for (unsigned int i = 0; i < 4; i++) {
		REG(0x08) = i == 3 ? 0x41 : 1;
		REG(0x60) = i == 0 ? 0 : i == 1 ? 3 : 1;
		REG(0x68) = i == 2 ? 479 : 480;
		assert(rkcif_dvp_isr(0, &dev) == IRQ_HANDLED && !REG(0x08));
		assert(!completed && REG(0) == 0xf003);
	}
	replacement = &c;
	REG(0x08) = 0x201;
	REG(0x60) = 2;
	assert(rkcif_dvp_isr(0, &dev) == IRQ_HANDLED && !REG(0x08));
	assert(completed == 1 && last == &b);
	assert(REG(0x1c) == 0x5000 && REG(0x20) == 0x6000);
	REG(0x08) = 1;
	REG(0x60) = 1;
	assert(rkcif_dvp_isr(0, &dev) == IRQ_HANDLED && !REG(0x08));
	assert(completed == 2 && last == &a);
	assert(REG(0x14) == 0x7000 && REG(0x18) == 0x8000);
	REG(0x08) = 1;
	s->stopping = true;
	assert(rkcif_dvp_isr(0, &dev) == IRQ_HANDLED && wakes == 1);
	assert(!s->stopping && !REG(0x04) && !(REG(0) & 1) && completed == 2);
	unsigned int stopped = writes;
	REG(0x08) = 0x201;
	REG(0x60) = 3;
	assert(rkcif_dvp_isr(0, &dev) == IRQ_NONE);
	assert(writes == stopped && completed == 2 && !(REG(0) & 1));
	setup();
	cif.match_data = &px30_vip_match_data;
	REG(0x08) = 0x200;

	assert(rkcif_dvp_isr(0, &dev) == IRQ_NONE && REG(0x08) == 0x200);
}

static void clock_checks(void)
{
	struct rkcif_device camera = { .clks_num = 3, .clks[2].clk = &pclk };
	struct device target = { &camera };

	camera.match_data = &rk3126_cif_match_data;
	phase_error = -EBUSY;
	assert(rkcif_runtime_resume(&target) == -EBUSY);
	assert(phases == 1 && enables == 0);
	phase_error = 0;
	assert(!rkcif_runtime_resume(&target));
	assert(phases == 2 && enables == 1);
	camera.match_data = &px30_vip_match_data;
	assert(!rkcif_runtime_resume(&target));
	assert(phases == 2 && enables == 2);
}

int main(void)
{
	clock_checks();
	format_checks();
	irq_checks();
	puts("PASS RK3126 YUYV capture registers, crop, IRQ and ping-pong");
	return 0;
}
