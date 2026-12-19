// Disposable QEMU guest with private /dev and no external disks.
#include <errno.h>
#include <fcntl.h>
#include <linux/dm-ioctl.h>
#include <linux/loop.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
#include "runtime.h"

#define CHECK(x) do { if (!(x)) { dprintf(1, "APEX failure line %d: %m\n", __LINE__); return 0; } } while (0)
#define FLAGS (MS_RDONLY | MS_NODEV | MS_NOSUID)

static int attach(const char *file, unsigned offset, unsigned size, int loop)
{
    int fd = open(file, O_RDONLY);
    CHECK(fd >= 0);
    struct loop_config config = {
        .fd = fd,
        .block_size = 4096,
        .info = {.lo_flags = LO_FLAGS_READ_ONLY, .lo_offset = offset, .lo_sizelimit = size},
    };
    // Device mapper can release its backing device asynchronously.
    for (unsigned attempt = 0; ioctl(loop, LOOP_CONFIGURE, &config); ++attempt) {
        CHECK(errno == EBUSY && attempt < 100);
        usleep(10000);
    }
    close(fd);
    return 1;
}

static int command(int ctl, unsigned op)
{
    _Alignas(8) unsigned char storage[1024] = {0};
    struct dm_ioctl *dm = (void *)storage;
    dm->version[0] = 4;
    dm->data_size = sizeof(storage);
    dm->data_start = sizeof(*dm);
    strcpy(dm->name, "runtime");
    if (op == DM_TABLE_LOAD) {
        dm->flags = DM_READONLY_FLAG;
        dm->target_count = 1;
        struct dm_target_spec *target = (void *)(storage + dm->data_start);
        strcpy(target->target_type, "verity");
        target->length = DATA_BLOCKS * 8;
        size_t capacity = sizeof(storage) - sizeof(*dm) - sizeof(*target);
        int n = snprintf((char *)(target + 1), capacity,
                         "1 /dev/loop0 /dev/loop0 4096 4096 %d %d sha256 %s %s",
                         DATA_BLOCKS, DATA_BLOCKS, ROOT_HASH, SALT);
        CHECK(n > 0 && (size_t)n < capacity);
        target->next = (sizeof(*target) + n + 8) & ~7U;
    }
    CHECK(!ioctl(ctl, op, dm));
    if (op == DM_DEV_CREATE)
        CHECK(!mknod("/dev/runtime", S_IFBLK | 0600, dm->dev));
    return 1;
}

int apex_ready(void)
{
    unsigned major_id, minor_id;
    FILE *dev = fopen("/sys/class/misc/device-mapper/dev", "r");
    CHECK(dev && fscanf(dev, "%u:%u", &major_id, &minor_id) == 2);
    fclose(dev);
    CHECK(!mknod("/dev/control", S_IFCHR | 0600, makedev(major_id, minor_id)));
    CHECK(!mknod("/dev/loop0", S_IFBLK | 0600, makedev(7, 0)));
    int ctl = open("/dev/control", O_RDWR);
    int loop = open("/dev/loop0", O_RDONLY);
    CHECK(loop >= 0 && ctl >= 0);
    CHECK(attach("/runtime.apex", OFFSET_BYTES, PAYLOAD_BYTES, loop));
    CHECK(command(ctl, DM_DEV_CREATE));
    CHECK(command(ctl, DM_TABLE_LOAD));
    CHECK(command(ctl, DM_DEV_SUSPEND));
    unsigned char block[4096];
    int fd = open("/dev/runtime", O_RDONLY);
    CHECK(fd >= 0);
    for (unsigned i = 0; i < DATA_BLOCKS; ++i)
        CHECK(read(fd, block, sizeof(block)) == sizeof(block));
    CHECK(read(fd, block, 1) == 0);
    close(fd);
    CHECK(!mkdir("/mnt/runtime", 0755));
    CHECK(!mount("/dev/runtime", "/mnt/runtime", "ext4", FLAGS, NULL));
    fd = open("/mnt/runtime/bin/linker", O_RDONLY);
    CHECK(fd >= 0 && read(fd, block, 20) == 20);
    CHECK(!memcmp(block, "\177ELF\1\1", 6) && block[18] == 40 && block[19] == 0);
    close(fd);
    CHECK(!umount("/mnt/runtime"));
    CHECK(command(ctl, DM_DEV_REMOVE));
    close(ctl);
    CHECK(!ioctl(loop, LOOP_CLR_FD));
    close(loop);
    loop = open("/dev/loop0", O_RDONLY);
    CHECK(loop >= 0);
    CHECK(attach("/fixture.img", 0, 0, loop));
    CHECK(!mount("/dev/loop0", "/mnt/runtime", "erofs", FLAGS, NULL));
    fd = open("/mnt/runtime/pattern", O_RDONLY);
    CHECK(fd >= 0);
    for (unsigned i = 0; i < 16; ++i) {
        CHECK(read(fd, block, sizeof(block)) == sizeof(block));
        for (unsigned j = 0; j < sizeof(block); ++j)
            CHECK(block[j] == (unsigned char)j);
    }
    close(fd);
    CHECK(!umount("/mnt/runtime"));
    CHECK(!ioctl(loop, LOOP_CLR_FD));
    close(loop);
    dprintf(1, "Runtime APEX dm-verity ext4 and LZ4 EROFS verified\n");
    return 1;
}
