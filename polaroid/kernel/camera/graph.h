// SPDX-License-Identifier: GPL-2.0-only
// Included only in the dummy-virt camera test. No physical MMIO or sensor DMA.
#include <linux/dma-mapping.h>
#include <linux/platform_device.h>
#include <linux/workqueue.h>
#include <media/videobuf2-dma-contig.h>
#include <media/v4l2-ioctl.h>
#include "graph.inc"

#ifdef CONFIG_SYNC_FILE
#include <linux/dma-fence.h>
#include <linux/file.h>
#include <linux/miscdevice.h>
#include <linux/sync_file.h>

/* Each control file owns one fence. Exported sync files take independent
 * references and can outlive the controller, including across Binder.
 */
static const char *camera_fence_name(struct dma_fence *fence)
{
	return "mid_camera_fence";
}

static const struct dma_fence_ops camera_fence_ops = {
	.get_driver_name = camera_fence_name,
	.get_timeline_name = camera_fence_name,
};

static int camera_fence_open(struct inode *inode, struct file *file)
{
	struct dma_fence *fence = kzalloc(sizeof(*fence), GFP_KERNEL);

	if (!fence)
		return -ENOMEM;
	dma_fence_init(fence, &camera_fence_ops, NULL, dma_fence_context_alloc(1), 1);
	file->private_data = fence;
	return 0;
}

static int camera_fence_finish(struct dma_fence *fence, int error)
{
	unsigned long flags;
	int ret = -EALREADY;

	dma_fence_lock_irqsave(fence, flags);
	if (!dma_fence_is_signaled_locked(fence)) {
		if (error)
			dma_fence_set_error(fence, error);
		dma_fence_signal_locked(fence);
		ret = 0;
	}
	dma_fence_unlock_irqrestore(fence, flags);
	return ret;
}

static long camera_fence_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	struct dma_fence *fence = file->private_data;
	struct sync_file *sync;
	int fd;

	switch (cmd) {
	case _IO('M', 1):
		fd = get_unused_fd_flags(O_CLOEXEC);
		if (fd < 0)
			return fd;
		sync = sync_file_create(fence);
		if (!sync) {
			put_unused_fd(fd);
			return -ENOMEM;
		}
		fd_install(fd, sync->file);
		return fd;
	case _IO('M', 2):
		return camera_fence_finish(fence, 0);
	case _IO('M', 3):
		return camera_fence_finish(fence, -EIO);
	default:
		return -ENOTTY;
	}
}

static int camera_fence_release(struct inode *inode, struct file *file)
{
	struct dma_fence *fence = file->private_data;

	camera_fence_finish(fence, -ECANCELED);
	dma_fence_put(fence);
	return 0;
}

static const struct file_operations camera_fence_fops = {
	.owner = THIS_MODULE,
	.open = camera_fence_open,
	.release = camera_fence_release,
	.unlocked_ioctl = camera_fence_ioctl,
};

static struct miscdevice camera_fence_device = {
	.minor = MISC_DYNAMIC_MINOR,
	.name = "mid_camera_fence",
	.mode = 0600,
	.fops = &camera_fence_fops,
};
#endif

static const struct software_node nodes[6];
static const struct property_entry sensor_ep[] = {
	PROPERTY_ENTRY_REF("remote-endpoint", &nodes[5]),
	{}
};
static const struct property_entry cif_ep[] = {
	PROPERTY_ENTRY_REF("remote-endpoint", &nodes[2]),
	PROPERTY_ENTRY_U32("bus-width", 8),
	PROPERTY_ENTRY_U32("hsync-active", 1),
	PROPERTY_ENTRY_U32("vsync-active", 1),
	PROPERTY_ENTRY_U32("pclk-sample", 1),
	{}
};

static const struct software_node nodes[6] = {
	SOFTWARE_NODE("virtual-gc0329", NULL, NULL),
	SOFTWARE_NODE("port@0", NULL, &nodes[0]),
	SOFTWARE_NODE("endpoint@0", sensor_ep, &nodes[1]),
	SOFTWARE_NODE("virtual-cif", NULL, NULL),
	SOFTWARE_NODE("port@0", NULL, &nodes[3]),
	SOFTWARE_NODE("endpoint@0", cif_ep, &nodes[4]),
};
static const struct software_node *group[] = {
	&nodes[0], &nodes[1], &nodes[2], &nodes[3], &nodes[4], &nodes[5], NULL
};

static int negotiate(struct rkcif_stream *s)
{
	struct v4l2_subdev *sd = &s->interface->sd;
	struct v4l2_subdev_route route = {
		.sink_pad = RKCIF_IF_PAD_SINK, .source_pad = RKCIF_IF_PAD_SRC,
		.flags = V4L2_SUBDEV_ROUTE_FL_ACTIVE,
	};
	struct v4l2_subdev_krouting routes = {
		.num_routes = 1, .len_routes = 1, .routes = &route,
	};
	struct v4l2_subdev_format sink = {
		.which = V4L2_SUBDEV_FORMAT_ACTIVE, .pad = RKCIF_IF_PAD_SINK,
		.format = { .width = 3840, .height = 2160, .code = MEDIA_BUS_FMT_YUYV8_1X16 },
	};
	struct v4l2_subdev_selection sel = {
		.which = V4L2_SUBDEV_FORMAT_ACTIVE, .pad = RKCIF_IF_PAD_SRC,
		.target = V4L2_SEL_TGT_CROP,
		.r = { .left = 1, .top = 9, .width = 639, .height = 479 },
	};
	struct v4l2_frmsizeenum size = { .pixel_format = V4L2_PIX_FMT_NV16M };
	struct v4l2_format fmt = {
		.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE,
		.fmt.pix_mp = { .width = 64, .height = 64, .pixelformat = V4L2_PIX_FMT_NV16M },
	};
	const struct v4l2_ioctl_ops *ops = s->vdev.ioctl_ops;
	/* video_drvdata resolves the registered node by minor. */
	struct inode *inode = devm_kzalloc(s->rkcif->dev, sizeof(*inode), GFP_KERNEL);
	struct file file = { .f_inode = inode };

	CHECK(inode);
	inode->i_rdev = MKDEV(VIDEO_MAJOR, s->vdev.minor);
	CHECK(!ops->vidioc_enum_framesizes(&file, NULL, &size));
	CHECK(size.type == V4L2_FRMSIZE_TYPE_DISCRETE &&
	      size.discrete.width == 640 && size.discrete.height == 480);
	CHECK(!ops->vidioc_try_fmt_vid_cap_mplane(&file, NULL, &fmt));
	CHECK(fmt.fmt.pix_mp.width == 640 && fmt.fmt.pix_mp.height == 480 &&
	      fmt.fmt.pix_mp.pixelformat == V4L2_PIX_FMT_NV16M &&
	      fmt.fmt.pix_mp.plane_fmt[1].sizeimage == 307200);
	CHECK(!v4l2_subdev_call_state_active(sd, pad, set_fmt, &sink));
	CHECK(sink.format.width == 640 && sink.format.height == 480 &&
	      sink.format.code == MEDIA_BUS_FMT_YUYV8_2X8);
	CHECK(!v4l2_subdev_call_state_active(sd, pad, set_selection, &sel));
	CHECK(!sel.r.left && !sel.r.top && sel.r.width == 640 && sel.r.height == 480);
	route.source_stream = 1;
	CHECK(v4l2_subdev_call_state_active(sd, pad, set_routing,
					    V4L2_SUBDEV_FORMAT_ACTIVE, &routes) == -EINVAL);
	route.source_stream = 0;
	CHECK(!v4l2_subdev_call_state_active(sd, pad, set_routing,
					     V4L2_SUBDEV_FORMAT_ACTIVE, &routes));
	sel.r.width = 0;
	CHECK(!v4l2_subdev_call_state_active(sd, pad, get_selection, &sel));
	CHECK(sel.r.width == 640 && sel.r.height == 480);
	return 0;
}

static int check_graph(struct rkcif_device *cif, struct v4l2_subdev *sensor)
{
	struct rkcif_interface *dvp = &cif->interfaces[RKCIF_DVP];
	struct rkcif_stream *s = &dvp->streams[RKCIF_ID0];
	struct v4l2_pix_format_mplane *pix = &s->pix;
	struct v4l2_subdev_selection sel = {
		.which = V4L2_SUBDEV_FORMAT_ACTIVE,
		.pad = RKCIF_IF_PAD_SRC,
		.target = V4L2_SEL_TGT_CROP,
	};
	bool armed = false;
	int ret;

	CHECK(dvp->remote && dvp->remote->sd == sensor);
	CHECK(sensor->devnode && dvp->sd.devnode && video_is_registered(&s->vdev));
	CHECK(media_pad_remote_pad_first(&dvp->pads[RKCIF_IF_PAD_SINK]) ==
	      &sensor->entity.pads[0]);
	CHECK(media_pad_remote_pad_first(&s->pad) == &dvp->pads[RKCIF_IF_PAD_SRC]);
	for (u32 pad = 0; pad < RKCIF_IF_PAD_MAX; pad++) {
		struct v4l2_subdev_format fmt = {
			.which = V4L2_SUBDEV_FORMAT_ACTIVE,
			.pad = pad,
		};

		CHECK(!v4l2_subdev_call_state_active(&dvp->sd, pad, get_fmt, &fmt));
		CHECK(fmt.format.width == 640 && fmt.format.height == 480 &&
		      fmt.format.code == MEDIA_BUS_FMT_YUYV8_2X8 &&
		      fmt.format.field == V4L2_FIELD_NONE);
	}
	CHECK(!v4l2_subdev_call_state_active(&dvp->sd, pad, get_selection, &sel));
	CHECK(!sel.r.left && !sel.r.top && sel.r.width == 640 && sel.r.height == 480);
	CHECK(pix->width == 640 && pix->height == 480 && pix->num_planes == 2 &&
	      pix->pixelformat == V4L2_PIX_FMT_NV12M);
	CHECK(pix->plane_fmt[0].bytesperline == 640 && pix->plane_fmt[0].sizeimage == 307200);
	CHECK(pix->plane_fmt[1].bytesperline == 640 && pix->plane_fmt[1].sizeimage == 153600);

	CHECK(!negotiate(s));
	writes = 0;
	CHECK(!video_device_pipeline_start(&s->vdev, &s->pipeline));
	ret = s->start_streaming(s);
	if (!ret) {
		ret = v4l2_subdev_enable_streams(&dvp->sd, RKCIF_IF_PAD_SRC, 1);
		if (!ret) {
			armed = !front_idle() && writes == 193 && v4l2_subdev_is_streaming(sensor) &&
				(readl(cif->base_addr) & BIT(0)) && readl(cif->base_addr + 4) &&
				readl(cif->base_addr + 0x24) == 640 &&
				readl(cif->base_addr + 0x28) == ((480 << 16) | 640);
			ret = v4l2_subdev_disable_streams(&dvp->sd, RKCIF_IF_PAD_SRC, 1);
		}
		s->stop_streaming(s);
	}
	video_device_pipeline_stop(&s->vdev);
	CHECK(!ret && armed && front_idle() && !clk_hw_is_prepared(clock_hw));
	CHECK(!(readl(cif->base_addr) & BIT(0)) && !readl(cif->base_addr + 4));
	pr_info("GC0329 CIF graph verified\n");
	return 0;
}

/* Inject status only. The driver owns the programmed addresses and queue. */
static irqreturn_t frame_end(struct rkcif_device *cif, u32 ready, u32 lines)
{
	writel(ready, cif->base_addr + 0x60);
	writel(lines, cif->base_addr + 0x68);
	writel(640, cif->base_addr + 0x6c);
	writel(BIT(0), cif->base_addr + 0x08);
	return rkcif_dvp_isr(0, cif->dev);
}

static int check_queue(struct rkcif_stream *s, u32 format, u32 uv_bytes)
{
	struct rkcif_device *cif = s->rkcif;
	struct vb2_queue *q = &s->buf_queue;
	struct v4l2_requestbuffers req = {
		.count = 3, .type = q->type, .memory = V4L2_MEMORY_MMAP,
	};
	struct v4l2_plane planes[2] = {};
	struct v4l2_buffer b = {
		.type = q->type, .memory = req.memory, .length = 2, .m.planes = planes,
	};

	struct v4l2_format fmt = {
		.type = q->type, .fmt.pix_mp.pixelformat = format,
	};
	const struct v4l2_ioctl_ops *ops = s->vdev.ioctl_ops;
	struct inode *inode = devm_kzalloc(cif->dev, sizeof(*inode), GFP_KERNEL);
	struct file file = { .f_inode = inode };

	CHECK(inode);
	inode->i_rdev = MKDEV(VIDEO_MAJOR, s->vdev.minor);
	CHECK(!ops->vidioc_s_fmt_vid_cap_mplane(&file, NULL, &fmt));
	CHECK(s->pix.pixelformat == format);
	CHECK(!vb2_reqbufs(q, &req) && req.count >= 3);
	CHECK(ops->vidioc_s_fmt_vid_cap_mplane(&file, NULL, &fmt) == -EBUSY);
	for (int i = 0; i < 3; i++) {
		b.index = i;
		CHECK(!vb2_qbuf(q, &cif->media_dev, &b));
	}
	/* A failed sensor start must release DMA and leave all buffers
	 * available to retry STREAMON without another QBUF.
	 */
	writes = 0;
	fail_at = 80;
	CHECK(vb2_streamon(q, q->type) == -EREMOTEIO);
	CHECK(writes == 80 && front_idle() && !clk_hw_is_prepared(clock_hw));
	CHECK(!s->dummy.vaddr && !vb2_is_streaming(q) && !readl(cif->base_addr + 4));
	for (int i = 0; i < 3; i++)
		CHECK(vb2_get_buffer(q, i)->state == VB2_BUF_STATE_QUEUED);
	writes = 0;
	fail_at = -1;
	CHECK(!vb2_streamon(q, q->type));
	CHECK(!front_idle() && writes == 193 && s->dummy.vaddr);
	CHECK(s->dummy.size == 307200 + uv_bytes);
	CHECK(s->dummy.vaddr == s->dummy.reserved);
	for (int i = 0; i < 2; i++) {
		struct vb2_buffer *vb = vb2_get_buffer(q, i);

		CHECK(vb && vb->state == VB2_BUF_STATE_ACTIVE);
		for (int j = 0; j < 2; j++)
			CHECK(readl(cif->base_addr + 0x14 + 8 * i + 4 * j) ==
			      vb2_dma_contig_plane_dma_addr(vb, j));
	}
	writel(BIT(9), cif->base_addr + 0x08);
	CHECK(rkcif_dvp_isr(0, cif->dev) == IRQ_HANDLED);
	CHECK(vb2_dqbuf(q, &b, true) == -EAGAIN);
	CHECK(frame_end(cif, 1, 479) == IRQ_HANDLED);
	CHECK(frame_end(cif, 3, 480) == IRQ_HANDLED);
	CHECK(vb2_dqbuf(q, &b, true) == -EAGAIN);
	for (int i = 0; i < 3; i++) {
		CHECK(frame_end(cif, BIT(i % 2), 480) == IRQ_HANDLED);
		CHECK(!vb2_dqbuf(q, &b, true));
		CHECK(b.index == i && b.sequence == i && !(b.flags & V4L2_BUF_FLAG_ERROR));
		CHECK(planes[0].bytesused == 307200 && planes[1].bytesused == uv_bytes);
	}
	CHECK(s->buffers[0]->is_dummy && s->buffers[1]->is_dummy);
	CHECK(readl(cif->base_addr + 0x18) == readl(cif->base_addr + 0x14) + 307200);
	CHECK(!vb2_qbuf(q, &cif->media_dev, &b));
	CHECK(frame_end(cif, 2, 480) == IRQ_HANDLED);
	CHECK(frame_end(cif, 1, 480) == IRQ_HANDLED);
	CHECK(vb2_dqbuf(q, &b, true) == -EAGAIN);
	CHECK(frame_end(cif, 2, 480) == IRQ_HANDLED);
	CHECK(!vb2_dqbuf(q, &b, true) && b.index == 2 && b.sequence == 3);
	CHECK(!vb2_streamoff(q, q->type));
	CHECK(!s->dummy.vaddr && front_idle() && !clk_hw_is_prepared(clock_hw));
	CHECK(frame_end(cif, 1, 480) == IRQ_NONE);
	/* Restart with a single buffer. The spare slot must be a sink. */
	writes = 0;
	b.index = 1;
	CHECK(!vb2_qbuf(q, &cif->media_dev, &b));
	CHECK(!vb2_streamon(q, q->type));
	CHECK(!s->buffers[0]->is_dummy && s->buffers[1]->is_dummy);
	CHECK(frame_end(cif, 1, 480) == IRQ_HANDLED);
	CHECK(!vb2_dqbuf(q, &b, true) && b.index == 1 && b.sequence == 0);
	CHECK(!vb2_qbuf(q, &cif->media_dev, &b));
	CHECK(frame_end(cif, 2, 480) == IRQ_HANDLED);
	CHECK(!s->buffers[1]->is_dummy);
	CHECK(!vb2_streamoff(q, q->type));
	CHECK(vb2_get_buffer(q, 1)->state == VB2_BUF_STATE_DEQUEUED);
	CHECK(!s->dummy.vaddr && front_idle() && !clk_hw_is_prepared(clock_hw));
	CHECK(!(readl(cif->base_addr) & BIT(0)) && !readl(cif->base_addr + 4));
	req.count = 0;
	CHECK(!vb2_reqbufs(q, &req));
	return 0;
}

static int exercise_queue(struct rkcif_device *cif)
{
	struct rkcif_stream *s = &cif->interfaces[RKCIF_DVP].streams[RKCIF_ID0];
	struct device *dev = cif->dev;
	void *old = dev_get_drvdata(dev);
	int ret;

	dma_addr_t sink = s->dummy.buffer.buff_addr[0];

	CHECK(s->dummy.reserved && !s->dummy.vaddr);
	dev_set_drvdata(dev, cif);
	pm_runtime_enable(dev);
	mutex_lock(&s->vlock);
	ret = check_queue(s, V4L2_PIX_FMT_NV12M, 153600);
	if (!ret)
		ret = check_queue(s, V4L2_PIX_FMT_NV16M, 307200);
	vb2_queue_release(&s->buf_queue);
	mutex_unlock(&s->vlock);
	pm_runtime_disable(dev);
	dev_set_drvdata(dev, old);
	if (!ret) {
		CHECK(s->dummy.reserved && !s->dummy.vaddr);
		CHECK(s->dummy.buffer.buff_addr[0] == sink);
		pr_info("GC0329 CIF VGA sink retained across formats and restarts\n");
	}
	if (!ret)
		pr_info("GC0329 CIF vb2 queue verified\n");
	return ret;
}

/* QEMU-only user ABI test. No physical input or untrusted DMA addresses. */
static bool live;
module_param(live, bool, 0);
static bool autostream;
module_param(autostream, bool, 0);
static struct rkcif_device *virtual_cif;

/* The queue, video node and vb2 release path all use vlock. Never retain
 * a buffer or its mapping across ticks, STREAMOFF or the next STREAMON.
 */
static int emit_frame(struct rkcif_stream *s, unsigned int slot)
{
	struct rkcif_device *cif = s->rkcif;
	struct rkcif_buffer *buffer;
	struct vb2_buffer *vb;
	unsigned int rows;
	u8 *luma, *chroma;

	lockdep_assert_held(&s->vlock);
	if (!vb2_is_streaming(&s->buf_queue) || !vb2_start_streaming_called(&s->buf_queue) ||
	    s->stopping || front_idle() || writes != 193 || slot > 1 ||
	    s->pix.width != 640 || s->pix.height != 480)
		return -EINVAL;
	buffer = s->buffers[slot];
	if (!buffer)
		return -EINVAL;
	if (buffer->is_dummy) {
		/* A dropped frame still rotates the hardware slot. The ISR
		 * can then replace the sink with a newly queued buffer.
		 */
		if (!autostream || !s->dummy.vaddr)
			return -EINVAL;
		goto irq;
	}
	vb = &buffer->vb.vb2_buf;
	rows = s->pix.pixelformat == V4L2_PIX_FMT_NV12M ? 240 : 480;
	if (vb->memory != VB2_MEMORY_MMAP || vb->state != VB2_BUF_STATE_ACTIVE ||
	    vb->num_planes != 2 || vb2_plane_size(vb, 0) < 640 * 480 ||
	    vb2_plane_size(vb, 1) < 640 * rows)
		return -EINVAL;
	for (int i = 0; i < 2; i++)
		if (readl(cif->base_addr + 0x14 + 8 * slot + 4 * i) !=
		    vb2_dma_contig_plane_dma_addr(vb, i))
			return -EINVAL;
	luma = vb2_plane_vaddr(vb, 0);
	chroma = vb2_plane_vaddr(vb, 1);
	if (!luma || !chroma)
		return -EINVAL;
	for (unsigned int y = 0; y < 480; y++)
		for (unsigned int x = 0; x < 640; x++)
			*luma++ = x + y + slot;
	for (unsigned int y = 0; y < rows; y++) {
		for (unsigned int x = 0; x < 640; x += 2) {
			*chroma++ = 64 + y + slot;
			*chroma++ = 192 + x + 1 + slot;
		}
	}
irq:
	return frame_end(cif, BIT(slot), 480) == IRQ_HANDLED ? 0 : -EIO;
}

static void camera_tick(struct work_struct *work);
static DECLARE_DELAYED_WORK(camera_clock, camera_tick);

static void camera_tick(struct work_struct *work)
{
	struct rkcif_device *cif = READ_ONCE(virtual_cif);
	struct rkcif_stream *s = &cif->interfaces[RKCIF_DVP].streams[RKCIF_ID0];

	/* Only the permanent live fixture starts this clock. Ping-pong
	 * switches frame_phase on each IRQ and STREAMON resets it to zero.
	 */
	schedule_delayed_work(&camera_clock, DIV_ROUND_CLOSEST(HZ, 15));
	mutex_lock(&s->vlock);
	emit_frame(s, s->frame_phase);
	mutex_unlock(&s->vlock);
}

static int inject_frame(const char *value, const struct kernel_param *param)
{
	struct rkcif_device *cif = READ_ONCE(virtual_cif);
	struct rkcif_stream *s;
	unsigned int slot;
	int ret;

	if (!cif || autostream || kstrtouint(value, 10, &slot) || slot > 1)
		return -EINVAL;
	s = &cif->interfaces[RKCIF_DVP].streams[RKCIF_ID0];
	mutex_lock(&s->vlock);
	ret = emit_frame(s, slot);
	mutex_unlock(&s->vlock);
	return ret;
}

static const struct kernel_param_ops frame_ops = { .set = inject_frame };
module_param_cb(frame, &frame_ops, NULL, 0200);

static int virtual_probe(struct platform_device *pdev)
{
	return 0;
}

/* QUERYCAP obtains its name from the parent driver. */
static struct platform_driver virtual_driver = {
	.driver = { .name = "virtual-cif", .suppress_bind_attrs = true },
	.probe = virtual_probe,
};

static int exercise_graph(struct i2c_client *client)
{
	struct platform_device *pdev;
	struct device *dev;
	struct rkcif_device *cif;
	int ret;

	ret = platform_driver_register(&virtual_driver);
	if (ret)
		return ret;
	pdev = platform_device_register_simple("virtual-cif", -1, NULL, 0);
	if (IS_ERR(pdev)) {
		ret = PTR_ERR(pdev);
		goto del_driver;
	}
	dev = &pdev->dev;
	if (dev->driver != &virtual_driver.driver) {
		ret = -ENODEV;
		goto unregister_root;
	}
	ret = device_add_software_node(dev, &nodes[3]);
	if (ret)
		goto unregister_root;
	ret = -ENOMEM;
	cif = devm_kzalloc(dev, sizeof(*cif), GFP_KERNEL);
	if (!cif)
		goto remove_node;
	cif->base_addr = (void __iomem *)devm_kzalloc(dev, 0x100, GFP_KERNEL);
	if (!cif->base_addr)
		goto remove_node;
	cif->dev = dev;
	cif->match_data = &rk3126_cif_match_data;
	cif->media_dev.dev = dev;
	strscpy(cif->media_dev.driver_name, "virtual-cif");
	strscpy(cif->media_dev.model, "RK3126 CIF test");
	strscpy(cif->v4l2_dev.name, "virtual-cif");
	media_device_init(&cif->media_dev);
	cif->v4l2_dev.mdev = &cif->media_dev;
	ret = v4l2_device_register(dev, &cif->v4l2_dev);
	if (ret)
		goto cleanup_media;
	ret = media_device_register(&cif->media_dev);
	if (ret)
		goto unregister_v4l2;
	v4l2_async_nf_init(&cif->notifier, &cif->v4l2_dev);
	cif->notifier.ops = &rkcif_notifier_ops;
	ret = dma_coerce_mask_and_coherent(dev, DMA_BIT_MASK(32));
	if (ret)
		goto cleanup_notifier;
	ret = rkcif_dvp_register(cif);
	if (ret)
		goto cleanup_notifier;
	ret = v4l2_async_nf_register(&cif->notifier);
	if (!ret) {
		ret = check_graph(cif, i2c_get_clientdata(client));
		if (!ret)
			ret = exercise_queue(cif);
#ifdef CONFIG_SYNC_FILE
		if (!ret && live)
			ret = misc_register(&camera_fence_device);
#endif
		if (!ret && live) {
			/* Keep this fixture until the disposable guest powers off. */
			dev_set_drvdata(dev, cif);
			pm_runtime_enable(dev);
			WRITE_ONCE(virtual_cif, cif);
			if (autostream)
				schedule_delayed_work(&camera_clock, DIV_ROUND_CLOSEST(HZ, 15));
			return 0;
		}
		v4l2_async_nf_unregister(&cif->notifier);
	}
	rkcif_dvp_unregister(cif);
cleanup_notifier:
	v4l2_async_nf_cleanup(&cif->notifier);
	media_device_unregister(&cif->media_dev);
unregister_v4l2:
	v4l2_device_unregister(&cif->v4l2_dev);
cleanup_media:
	media_device_cleanup(&cif->media_dev);
remove_node:
	device_remove_software_node(dev);
unregister_root:
	platform_device_unregister(pdev);
del_driver:
	platform_driver_unregister(&virtual_driver);
	return ret;
}
