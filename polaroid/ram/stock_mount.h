// QEMU virt only. Require the exact read-only virtual disk before loading any stock code.
static int equals(const char *path, const char *expected)
{
    char bytes[32];
    long fd = syscall5(5, (word)path, 0, 0, 0, 0);
    if (fd < 0)
        return 0;
    long n = syscall5(3, fd, (word)bytes, sizeof(bytes), 0, 0);
    syscall5(6, fd, 0, 0, 0, 0);
    if (n <= 0)
        return 0;
    for (long i = 0; i < n; ++i)
        if (!expected[i] || bytes[i] != expected[i])
            return 0;
    return !expected[n];
}

static int stock_mount(void)
{
    return equals("/sys/block/vda/size", "30777344\n") &&
           equals("/sys/block/vda/ro", "1\n") &&
           equals("/sys/block/vda/vda11/start", "614400\n") &&
           equals("/sys/block/vda/vda11/size", "4194304\n") &&
           equals("/sys/block/vda/vda13/start", "4939776\n") &&
           directory("/stockdev") && mount_fs("devtmpfs", "/stockdev", 10, 0) &&
           !syscall5(21, (word)"/stockdev/vda11", (word)"/system", (word)"ext4",
                     7, (word)"noload") && // MS_RDONLY | MS_NOSUID | MS_NODEV
           syscall5(5, (word)"/system/build.prop", 1, 0, 0, 0) == -30; // EROFS
}
