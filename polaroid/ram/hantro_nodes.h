// Select the single decoder interface of the separate RK3126 lab tree.
// Enumerating media controllers avoids opening unrelated camera nodes.
#pragma once
static int decoder_nodes(int *media, int *video)
{
    char path[40];
    struct media_device_info info = {0};
    for (unsigned i = 0; i < 32; ++i) {
        snprintf(path, sizeof(path), "/dev/media%u", i);
        int fd = open(path, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
        if (fd < 0)
            continue;
        if (!ioctl(fd, MEDIA_IOC_DEVICE_INFO, &info) &&
            !strncmp(info.driver, "hantro-vpu", sizeof(info.driver)) &&
            !strncmp(info.bus_info, "platform:10106000.video-codec", sizeof(info.bus_info))) {
            *media = fd;
            break;
        }
        close(fd);
    }
    CHECK(*media >= 0);
    struct media_v2_interface iface = {0};
    struct media_v2_topology topo = {.num_interfaces = 1, .ptr_interfaces = (uintptr_t)&iface};
    CHECK(ioctl(*media, MEDIA_IOC_G_TOPOLOGY, &topo) == 0 && topo.num_interfaces == 1);
    CHECK(iface.intf_type == MEDIA_INTF_T_V4L_VIDEO);
    dev_t device = makedev(iface.devnode.major, iface.devnode.minor);
    for (unsigned i = 0; i < 256; ++i) {
        struct stat st;
        snprintf(path, sizeof(path), "/dev/video%u", i);
        if (lstat(path, &st) || !S_ISCHR(st.st_mode) || st.st_rdev != device)
            continue;
        *video = open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
        CHECK(*video >= 0 && !fstat(*video, &st) && S_ISCHR(st.st_mode) && st.st_rdev == device);
        return 1;
    }
    return 0;
}
