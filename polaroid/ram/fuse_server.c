// QEMU only. A single synthetic media file backed by the isolated data volume.
#include <errno.h>
#include <fcntl.h>
#include <selinux/selinux.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <unistd.h>
#include "fuse_i.h"

#define CHECK(x) do { if (!(x)) _exit(__LINE__); } while (0)
#define UPPER "/mnt/user/0/emulated"
#define VISIBLE "/storage/emulated"
static struct fuse_session *session;
static int backing;
static unsigned reads, writes, syncs;

static void describe(fuse_ino_t node, struct stat *st)
{
    CHECK(!fstat(backing, st));
    st->st_ino = node;
    st->st_mode = node != 3 ? S_IFDIR | 0755 : S_IFREG | 0660;
}

static void lookup(fuse_req_t req, fuse_ino_t parent, const char *name)
{
    struct fuse_entry_param entry = {0};
    if (parent == FUSE_ROOT_ID && !strcmp(name, "0"))
        entry.ino = 2;
    else if (parent == 2 && !strcmp(name, "mid4x10.bin"))
        entry.ino = 3;
    else {
        fuse_reply_err(req, ENOENT);
        return;
    }
    describe(entry.ino, &entry.attr);
    CHECK(!fuse_reply_entry(req, &entry));
}

static void attributes(fuse_req_t req, fuse_ino_t node, struct fuse_file_info *fi)
{
    struct stat st;
    describe(node, &st);
    CHECK(!fuse_reply_attr(req, &st, 0));
}

static void open_file(fuse_req_t req, fuse_ino_t node, struct fuse_file_info *fi)
{
    CHECK(node == 3 && fuse_req_ctx(req)->uid == 2000);
    fi->direct_io = 1;
    CHECK(!fuse_reply_open(req, fi));
}

static void read_file(fuse_req_t req, fuse_ino_t node, size_t size, off_t off,
                      struct fuse_file_info *fi)
{
    char *buf = malloc(size);
    CHECK(buf && fuse_req_ctx(req)->uid == 2000);
    ssize_t n = pread(backing, buf, size, off);
    CHECK(n >= 0 && !fuse_reply_buf(req, buf, n));
    free(buf);
    reads++;
}

static void write_file(fuse_req_t req, fuse_ino_t node, const char *buf, size_t size,
                       off_t off, struct fuse_file_info *fi)
{
    CHECK(fuse_req_ctx(req)->uid == 2000);
    CHECK(pwrite(backing, buf, size, off) == (ssize_t)size);
    CHECK(!fuse_reply_write(req, size));
    writes++;
}

static void sync_file(fuse_req_t req, fuse_ino_t node, int data_only, struct fuse_file_info *fi)
{
    CHECK(!fsync(backing) && !fuse_reply_err(req, 0));
    syncs++;
}

static void release(fuse_req_t req, fuse_ino_t node, struct fuse_file_info *fi)
{
    CHECK(!fuse_reply_err(req, 0));
    fuse_session_exit(session);
}

void _start(void)
{
    const struct fuse_lowlevel_ops ops = {
        .lookup = lookup, .getattr = attributes, .open = open_file,
        .read = read_file, .write = write_file, .fsync = sync_file, .release = release,
    };
    char *context = NULL;
    CHECK(getcon(&context) == 0 && !strcmp(context, "u:r:vold:s0"));
    freecon(context);
    // Android assigns per-user media directory creation to vold.
    CHECK(!setfscreatecon("u:object_r:media_rw_data_file:s0"));
    CHECK(!mkdir("/data/media/0", 02770) || errno == EEXIST);
    CHECK(!setfscreatecon(NULL));
    CHECK(!chown("/data/media/0", 1023, 1023));
    CHECK(!chmod("/data/media/0", 02770));
    backing = open("/data/media/0/mid4x10.bin", O_RDWR | O_CREAT | O_NOFOLLOW, 0600);
    CHECK(backing >= 0);
    int fd = open("/dev/fuse", O_RDWR | O_CLOEXEC);
    CHECK(fd >= 0);
    char opts[128];
    // Match Android 17 vold MountUserFuse, including the absence of default_permissions.
    snprintf(opts, sizeof(opts), "fd=%i,rootmode=40000,allow_other,user_id=0,group_id=0,", fd);
    CHECK(!mount("/dev/fuse", UPPER, "fuse",
                 MS_NOSUID | MS_NODEV | MS_NOEXEC | MS_NOATIME | MS_LAZYTIME, opts));
    struct fuse_args args = FUSE_ARGS_INIT(0, NULL);
    CHECK(!fuse_opt_add_arg(&args, UPPER));
    session = fuse_session_new(&args, &ops, sizeof(ops), NULL);
    CHECK(session);
    session->fd = fd;
    CHECK(!mount(UPPER, VISIBLE, NULL, MS_BIND, NULL));
    CHECK(!fuse_session_loop(session));
    CHECK(reads && writes && syncs);
    CHECK(!umount2(VISIBLE, MNT_DETACH));
    CHECK(!umount2(UPPER, MNT_DETACH));
    fuse_session_destroy(session);
    fuse_opt_free_args(&args);
    CHECK(!close(backing));
    _exit(0);
}
