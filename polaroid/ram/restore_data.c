// QEMU virt PID 1, isolated temporary ext4 only. Never execute captured files.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

static int index_now;
static void stop(int line)
{
    if (line) dprintf(1, "Restore check failed at %d entry %d errno %d\n", line, index_now, errno);
    reboot(RB_AUTOBOOT);
    for (;;) pause();
}
#define CHECK(expr) do { if (!(expr)) stop(__LINE__); } while (0)

struct entry {
    uint32_t length, mode, uid, gid, sec, nsec, label, digest, size;
};
static struct record {
    struct entry e;
    char path[512], label[256], digest[20];
} records[833];
static char buf[65536], actual[65536];

static void attr(const char *path, const char *key, const char *value, size_t len, int writing)
{
    if (writing && len) CHECK(!lsetxattr(path, key, value, len, 0));
    ssize_t n = lgetxattr(path, key, actual, sizeof(actual));
    if (!len) CHECK(n == -1 && errno == ENODATA);
    else CHECK(n == (ssize_t)len && !memcmp(actual, value, len));
}

static void metadata(struct record *r, int writing)
{
    struct entry e = r->e;
    if (writing) {
        struct timespec times[2] = {{0, UTIME_OMIT}, {e.sec, e.nsec}};
        CHECK(!lchown(r->path, e.uid, e.gid));
        if (!S_ISLNK(e.mode)) CHECK(!chmod(r->path, e.mode & 07777));
        CHECK(!utimensat(AT_FDCWD, r->path, times, AT_SYMLINK_NOFOLLOW));
    }
    attr(r->path, "security.selinux", r->label, e.label, writing);
    attr(r->path, "security.restorecon_last", r->digest, e.digest, writing);
    struct stat s;
    CHECK(!lstat(r->path, &s));
    CHECK(s.st_mode == e.mode && s.st_uid == e.uid && s.st_gid == e.gid);
    CHECK(s.st_mtim.tv_sec == e.sec && s.st_mtim.tv_nsec == (long)e.nsec);
    if (!S_ISDIR(e.mode)) CHECK(s.st_size == e.size);
}

static void transfer(FILE *input, struct record *r, int writing)
{
    CHECK(fread(&r->e, sizeof(r->e), 1, input) == 1);
    struct entry e = r->e;
    CHECK(e.length > 0 && e.length < sizeof(r->path) && e.label > 0 && e.label <= sizeof(r->label));
    CHECK(e.digest == 0 || e.digest == sizeof(r->digest));
    CHECK(fread(r->path, 1, e.length, input) == e.length && strlen(r->path) == e.length);
    CHECK(!strcmp(r->path, "/data") || !strncmp(r->path, "/data/", 6));
    CHECK(!strstr(r->path, "/.."));
    CHECK(fread(r->label, 1, e.label, input) == e.label);
    CHECK(fread(r->digest, 1, e.digest, input) == e.digest);
    if (S_ISDIR(e.mode)) {
        CHECK(!e.size);
        if (writing && mkdir(r->path, 0700))
            CHECK(errno == EEXIST && (!strcmp(r->path, "/data") || !strcmp(r->path, "/data/lost+found")));
        struct stat s;
        CHECK(!lstat(r->path, &s) && S_ISDIR(s.st_mode));
    } else if (S_ISLNK(e.mode)) {
        CHECK(e.size && e.size < sizeof(buf) && fread(buf, 1, e.size, input) == e.size);
        buf[e.size] = 0;
        if (writing) CHECK(!symlink(buf, r->path));
        CHECK(readlink(r->path, actual, sizeof(actual)) == (ssize_t)e.size && !memcmp(buf, actual, e.size));
    } else {
        CHECK(S_ISREG(e.mode));
        int fd = open(r->path, O_NOFOLLOW | (writing ? O_CREAT|O_EXCL|O_WRONLY : O_RDONLY), 0600);
        CHECK(fd >= 0);
        for (size_t left = e.size; left;) {
            size_t n = left < sizeof(buf) ? left : sizeof(buf);
            CHECK(fread(buf, 1, n, input) == n);
            if (writing) CHECK(write(fd, buf, n) == (ssize_t)n);
            else CHECK(read(fd, actual, n) == (ssize_t)n && !memcmp(buf, actual, n));
            left -= n;
        }
        CHECK(!close(fd));
    }
}

int main(void)
{
    if (getpid() != 1) return 1;
    CHECK(!mount("devtmpfs", "/dev", "devtmpfs", MS_NOSUID, NULL));
    FILE *input = fopen("/manifest", "rb");
    CHECK(input);
    int writing = fgetc(input);
    CHECK(writing == 0 || writing == 1);
    int fd = open("/dev/vda", O_RDONLY), ro;
    uint64_t bytes;
    CHECK(fd >= 0 && !ioctl(fd, BLKROGET, &ro) && ro == !writing);
    CHECK(!ioctl(fd, BLKGETSIZE64, &bytes) && bytes == 256ULL * 1024 * 1024);
    CHECK(!close(fd));
    CHECK(!mount("/dev/vda", "/data", "ext4", MS_NODEV|MS_NOSUID|MS_NOEXEC|MS_NOATIME|
                 (writing ? 0 : MS_RDONLY), writing ? NULL : "noload"));
    for (index_now = 0; index_now < 833; ++index_now) transfer(input, &records[index_now], writing);
    CHECK(fgetc(input) == EOF && feof(input) && !fclose(input));
    // Set directory timestamps last so creating children cannot invalidate them.
    while (--index_now >= 0) metadata(&records[index_now], writing);
    CHECK(!umount("/data"));
    dprintf(1, "Userdata ext4 %s 833 entries\n", writing ? "restored" : "verified");
    stop(0);
    return 0;
}
