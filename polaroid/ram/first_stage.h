// QEMU-only prerequisite checks based on AOSP 17 first_stage_init.cpp.
// Use the ARM EABI syscall numbers from Linux arch/arm/tools/syscall.tbl.
static int mount_fs(const char *type, const char *path, word flags, const char *data)
{
    if (!syscall5(21, (word)type, (word)path, (word)type, flags, (word)data))
        return 1;
    say("mount failed: ");
    say(path);
    say("\n");
    return 0;
}

static int created(long result, const char *path)
{
    if (!result)
        return 1;
    say("creation failed: ");
    say(path);
    say("\n");
    return 0;
}

static int directory(const char *path)
{
    return created(syscall5(39, (word)path, 0755, 0, 0, 0), path);
}

static int node(const char *path, word major, word minor, word permissions)
{
    return created(syscall5(14, (word)path, 0020000 | permissions,
                            (major << 8) | minor, 0, 0), path);
}

static int controllers(void)
{
    say("cgroup2 controllers: ");
    return first_line("/sys/fs/cgroup/cgroup.controllers");
}

static int first_stage_mounts(void)
{
    const word readproc = 3009; // AID_READPROC
    syscall5(60, 0, 0, 0, 0, 0);
    if (!mount_fs("tmpfs", "/dev", 2, "mode=0755") ||
        !directory("/dev/pts") || !directory("/dev/socket") || !directory("/dev/dm-user") ||
        !mount_fs("devpts", "/dev/pts", 0, 0) ||
        !mount_fs("proc", "/proc", 0, "hidepid=2,gid=3009") ||
        syscall5(206, 1, (word)&readproc, 0, 0, 0) ||
        !directory("/sys") || !mount_fs("sysfs", "/sys", 0, 0) ||
        !mount_fs("selinuxfs", "/sys/fs/selinux", 0, 0))
        return 0;

    say("SELinux policy format supported: ");
    if (!first_line("/sys/fs/selinux/policyvers") ||
        !node("/dev/kmsg", 1, 11, 0600) || !node("/dev/random", 1, 8, 0666) ||
        !node("/dev/urandom", 1, 9, 0666) || !node("/dev/ptmx", 5, 2, 0666) ||
        !node("/dev/null", 1, 3, 0666))
        return 0;

    return directory("/mnt") && mount_fs("tmpfs", "/mnt", 14, "mode=0755,uid=0,gid=1000") &&
           directory("/mnt/vendor") && directory("/mnt/product") &&
           directory("/debug_ramdisk") &&
           mount_fs("tmpfs", "/debug_ramdisk", 14, "mode=0755,uid=0,gid=0") &&
           directory("/second_stage_resources") &&
           mount_fs("tmpfs", "/second_stage_resources", 14, "mode=0755,uid=0,gid=0") &&
           mount_fs("cgroup2", "/sys/fs/cgroup", 14, 0) &&
           controllers();
}
