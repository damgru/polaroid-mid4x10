// SPDX-License-Identifier: GPL-2.0-only
// Included only in the dummy-virt camera test. No physical MMIO or DMA.
#include <media/v4l2-ioctl.h>
#include "graph.inc"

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
			armed = !pwdn && writes == 193 && v4l2_subdev_is_streaming(sensor) &&
				(readl(cif->base_addr) & BIT(0)) && readl(cif->base_addr + 4) &&
				readl(cif->base_addr + 0x24) == 640 &&
				readl(cif->base_addr + 0x28) == ((480 << 16) | 640);
			ret = v4l2_subdev_disable_streams(&dvp->sd, RKCIF_IF_PAD_SRC, 1);
		}
		s->stop_streaming(s);
	}
	video_device_pipeline_stop(&s->vdev);
	CHECK(!ret && armed && pwdn && !clk_hw_is_prepared(clock_hw));
	CHECK(!(readl(cif->base_addr) & BIT(0)) && !readl(cif->base_addr + 4));
	pr_info("GC0329 CIF graph verified\n");
	return 0;
}

static int exercise_graph(struct i2c_client *client)
{
	struct device *dev = root_device_register("virtual-cif");
	struct rkcif_device *cif;
	int ret;

	if (IS_ERR(dev))
		return PTR_ERR(dev);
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
	/* A root device has no driver to supply the default names. */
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
	ret = rkcif_dvp_register(cif);
	if (ret)
		goto cleanup_notifier;
	ret = v4l2_async_nf_register(&cif->notifier);
	if (!ret) {
		ret = check_graph(cif, i2c_get_clientdata(client));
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
	root_device_unregister(dev);
	return ret;
}
