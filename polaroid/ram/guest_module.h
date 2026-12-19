// Helpers for QEMU-only module probes. Caller provides CHECK.
#pragma once
#include <fcntl.h>
#include <stdio.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <unistd.h>

static int load(const char *path)
{
    int fd = open(path, O_RDONLY);
    CHECK(fd >= 0);
    CHECK(syscall(__NR_finit_module, fd, "", 0) == 0);
    close(fd);
    return 1;
}

static int node(const char *path, const char *name)
{
    char text[32] = {0};
    unsigned major, minor;
    int fd = open(path, O_RDONLY);
    CHECK(fd >= 0 && read(fd, text, sizeof(text) - 1) > 0);
    close(fd);
    CHECK(sscanf(text, "%u:%u", &major, &minor) == 2);
    return mknod(name, S_IFCHR | 0600, makedev(major, minor)) == 0;
}
