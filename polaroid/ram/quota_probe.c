// QEMU only. Mirror installd QuotaUtils' mount discovery and Q_GETQUOTA calls.
#include <mntent.h>
#include <selinux/selinux.h>
#include <string.h>
#include <sys/quota.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) _exit(__LINE__); } while (0)

static unsigned long long occupied(const char *device, int type, int id)
{
    struct dqblk dq = {0};
    CHECK(!quotactl(QCMD(Q_GETQUOTA, type), device, id, (char *)&dq));
    CHECK(dq.dqb_valid & QIF_SPACE);
    return dq.dqb_curspace;
}

void _start(void)
{
    char *context = NULL;
    CHECK(!getcon(&context) && !strcmp(context, "u:r:installd:s0"));
    freecon(context);
    FILE *mounts = setmntent("/proc/mounts", "r");
    CHECK(mounts);
    struct mntent *entry;
    while ((entry = getmntent(mounts))) {
        if (strcmp(entry->mnt_dir, "/data"))
            continue;
        const char *device = entry->mnt_fsname;
        CHECK(!strcmp(device, "/dev/block/mmcblk0p3"));
        // The FUSE fixture is owned by root, inherits media_rw and uses project 0.
        CHECK(occupied(device, USRQUOTA, 0) >= 131101);
        CHECK(occupied(device, GRPQUOTA, 1023) >= 131101);
        CHECK(occupied(device, PRJQUOTA, 0) >= 131101);
        endmntent(mounts);
        _exit(0);
    }
    _exit(1);
}
