// QEMU-only AIDL-style metadata and unprivileged Mapper5 client.
#include <android/hardware/graphics/mapper/IMapper.h>
#include <hardware/gralloc.h>
#include <dlfcn.h>
#include <sys/stat.h>
#include <sys/mount.h>
#include <sys/syscall.h>
#include <sys/socket.h>
#include <dirent.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <grp.h>

static constexpr int kRead = GRALLOC_USAGE_SW_READ_OFTEN;
static constexpr int kCpu = kRead | GRALLOC_USAGE_SW_WRITE_OFTEN;
static constexpr int kSurface = kCpu | GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_HW_COMPOSER;

#define CHECK(x)                                                                 \
    do {                                                                         \
        if (!(x)) {                                                              \
            dprintf(1, "VKMS FAIL line %d: %s errno=%d\n", __LINE__, #x, errno); \
            _exit(77);                                                           \
        }                                                                        \
    } while (0)

static void* load(const char* name) {
    void* lib = dlopen(name, RTLD_NOW | RTLD_LOCAL);
    if (!lib) dprintf(1, "VKMS dlopen %s\n", dlerror());
    CHECK(lib);
    return lib;
}

// Do not accept an accidental inherited KMS descriptor in the child.
static bool holds(unsigned minorid) {
    DIR* dir = opendir("/proc/self/fd");
    CHECK(dir);
    bool found = false;
    while (auto* entry = readdir(dir)) {
        if (entry->d_name[0] == '.') continue;
        struct stat st{};
        CHECK(fstat(atoi(entry->d_name), &st) == 0);
        if (S_ISCHR(st.st_mode) && st.st_rdev == makedev(226, minorid)) found = true;
    }
    CHECK(closedir(dir) == 0);
    return found;
}

struct Packet {
    int w, h, stride, bytes;
    alignas(8) char raw[1024];
};

static void transfer(int sock, Packet& p, bool sending, int count) {
    CHECK(count > 0 && count <= 3);
    size_t bytes = count * sizeof(int);
    iovec iov{&p, sizeof(p)};
    alignas(cmsghdr) char aux[CMSG_SPACE(3 * sizeof(int))] = {};
    msghdr m{};
    m.msg_iov = &iov;
    m.msg_iovlen = 1;
    m.msg_control = aux;
    m.msg_controllen = CMSG_SPACE(bytes);
    auto h = reinterpret_cast<native_handle_t*>(p.raw);
    if (sending) {
        cmsghdr* c = CMSG_FIRSTHDR(&m);
        c->cmsg_level = SOL_SOCKET;
        c->cmsg_type = SCM_RIGHTS;
        c->cmsg_len = CMSG_LEN(bytes);
        memcpy(CMSG_DATA(c), h->data, bytes);
        CHECK(sendmsg(sock, &m, 0) == sizeof(p));
    } else {
        CHECK(recvmsg(sock, &m, MSG_CMSG_CLOEXEC) == sizeof(p) &&
              !(m.msg_flags & (MSG_CTRUNC | MSG_TRUNC)));
        cmsghdr* c = CMSG_FIRSTHDR(&m);
        CHECK(c && c->cmsg_level == SOL_SOCKET && c->cmsg_type == SCM_RIGHTS &&
              c->cmsg_len == CMSG_LEN(bytes));
        CHECK(h->numFds == count && h->numInts > 0 && h->numInts < 200 &&
              p.bytes == int(sizeof(native_handle_t)) + int(sizeof(int)) * (count + h->numInts));
        memcpy(h->data, CMSG_DATA(c), bytes);
    }
}

// CPU-render a coordinate-dependent RGBA pattern. No EGL or SurfaceFlinger here.
static uint32_t color(int x, int y) { return 0xff000000u | ((x * 237 + y * 1337) ^ 0x43ac2f); }

// A second VKMS instance forces PRIME attachment instead of the same-device
// GEM shortcut. Expose only its render node, never the producer's render node.
static void second_device() {
    CHECK(mkdir("/vkms-test", 0700) == 0);
    CHECK(mount("none", "/vkms-test", "configfs", MS_NODEV | MS_NOSUID | MS_NOEXEC, nullptr) == 0);
    CHECK(mkdir("/vkms-test/vkms/peer", 0700) == 0);
    CHECK(chdir("/vkms-test/vkms/peer") == 0);
    CHECK(!mkdir("planes/p0", 0700) && !mkdir("crtcs/c0", 0700));
    CHECK(!mkdir("encoders/e0", 0700) && !mkdir("connectors/out0", 0700));
    const char* crtc = "/vkms-test/vkms/peer/crtcs/c0";
    CHECK(!symlink(crtc, "planes/p0/possible_crtcs/c0"));
    CHECK(!symlink(crtc, "encoders/e0/possible_crtcs/c0"));
    CHECK(!symlink("/vkms-test/vkms/peer/encoders/e0", "connectors/out0/possible_encoders/e0"));
    auto enable = [](const char* path) {
        int fd = open(path, O_WRONLY);
        CHECK(fd >= 0 && write(fd, "1", 1) == 1 && !close(fd));
    };
    enable("planes/p0/type");
    enable("enabled");
    CHECK(!chdir("/"));
    struct stat display{}, render{};
    CHECK(!stat("/sys/class/drm/card0/device", &display));
    CHECK(!stat("/sys/class/drm/renderD129/device", &render));
    CHECK(display.st_dev == render.st_dev && display.st_ino != render.st_ino);

}

// Check both camera formats with independent mappings on either side of
// the socket. Only the producer can use card0. Use a padded second width.
static void camera_frames(int sock, const AIMapperV5* api, gralloc_module_t* hal,
                          alloc_device_t* alloc, unsigned render) {
    const int count = access("/metadata", F_OK) == 0 ? 3 : 2;
    for (int n = 0; n < 2; ++n) {
        const int width = n ? 638 : 640, height = 480;
        Packet p{};
        if (!api) {
            p.w = width;
            p.h = height;
            buffer_handle_t h = nullptr;
            int format = n ? HAL_PIXEL_FORMAT_IMPLEMENTATION_DEFINED : HAL_PIXEL_FORMAT_YCbCr_420_888;
            int usage = kCpu | GRALLOC_USAGE_HW_TEXTURE | GRALLOC_USAGE_HW_CAMERA_WRITE;
            if (count == 3) {
                using Make = int (*)(int, int, int, int, buffer_handle_t*, int*);
                auto make = reinterpret_cast<Make>(dlsym(load("metadata.so"), "make_buffer"));
                CHECK(make && !make(width, height, usage, format, &h, &p.stride));
            } else {
                CHECK(!alloc->alloc(alloc, width, height, format, usage, &h, &p.stride));
            }
            CHECK(h && h->numFds == count && h->numInts > 0 && h->numInts < 200 && p.stride == 640);
            android_ycbcr view{};
            CHECK(!hal->lock_ycbcr(hal, h, GRALLOC_USAGE_SW_WRITE_OFTEN, 0, 0, width, height, &view));
            CHECK(view.y && view.cb && view.ystride == 640 && view.cstride == 640 &&
                  view.chroma_step == 2 && view.cr == static_cast<uint8_t*>(view.cb) + 1);
            for (int y = 0; y < height; ++y)
                for (int x = 0; x < width; ++x)
                    static_cast<uint8_t*>(view.y)[y * view.ystride + x] = x + y + n;
            for (int y = 0; y < height / 2; ++y)
                for (int x = 0; x < width; x += 2) {
                    static_cast<uint8_t*>(view.cb)[y * view.cstride + x] = 64 + y;
                    static_cast<uint8_t*>(view.cr)[y * view.cstride + x] = 192 + x;
                }
            CHECK(!hal->unlock(hal, h));
            p.bytes = sizeof(native_handle_t) + sizeof(int) * (h->numInts + count);
            memcpy(p.raw, h, p.bytes);
            transfer(sock, p, true, count);
            CHECK(!alloc->free(alloc, h));
            CHECK(write(sock, "F", 1) == 1);
            char ack;
            CHECK(read(sock, &ack, 1) == 1 && ack == 'Y');
            continue;
        }
        transfer(sock, p, false, count);
        char ack;
        CHECK(read(sock, &ack, 1) == 1 && ack == 'F');
        CHECK(p.w == width && p.h == height && p.stride == 640);
        auto h = reinterpret_cast<native_handle_t*>(p.raw);
        buffer_handle_t imported = nullptr;
        CHECK(!api->importBuffer(h, &imported) && imported && imported != h);
        for (int i = 0; i < count; ++i) CHECK(!close(h->data[i]));
        CHECK(!holds(0) && holds(render));
        void* addr = nullptr;
        CHECK(!api->lock(imported, kRead, {0, 0, width, height}, -1, &addr) && addr);
        auto bytes = static_cast<const uint8_t*>(addr);
        for (int y = 0; y < height; ++y)
            for (int x = 0; x < width; ++x)
                CHECK(bytes[y * p.stride + x] == uint8_t(x + y + n));
        bytes += p.stride * height;
        for (int y = 0; y < height / 2; ++y)
            for (int x = 0; x < width; x += 2) {
                CHECK(bytes[y * p.stride + x] == uint8_t(64 + y));
                CHECK(bytes[y * p.stride + x + 1] == uint8_t(192 + x));
            }
        int fence = -1;
        CHECK(!api->unlock(imported, &fence) && fence == -1 && !api->freeBuffer(imported));
        dprintf(1, "VKMS camera NV12 %dx%d renderD%u pixels verified\n", width, height, render);
        CHECK(write(sock, "Y", 1) == 1);
    }
}

static void client(int sock, bool control, int count, unsigned render) {
    CHECK(setgroups(0, nullptr) == 0 && setgid(10064) == 0 && setuid(10064) == 0);
    CHECK(geteuid() == 10064 && !holds(0) && !holds(128) && !holds(129));
    CHECK(open("/dev/dri/card0", O_RDWR) == -1 && errno == EACCES);
    char marker;
    CHECK(read(sock, &marker, 1) == 1 && marker == 'R');
    auto loader = reinterpret_cast<decltype(&AIMapper_loadIMapper)>(
        dlsym(load("mapper.minigbm.so"), "AIMapper_loadIMapper"));
    AIMapper* mapper = nullptr;
    CHECK(loader && !loader(&mapper) && mapper && mapper->version == AIMAPPER_VERSION_5);
    auto& api = mapper->v5;
    for (int n = 0; n < 2; ++n) {
        Packet p{};
        transfer(sock, p, false, count);
        CHECK(p.w == (n ? 1 : 1024) && p.h == (n ? 1 : 600) && p.stride >= p.w && p.stride <= 4096);
        auto h = reinterpret_cast<native_handle_t*>(p.raw);
        struct stat st{};
        CHECK(!fstat(h->data[0], &st) && st.st_size >= p.stride * p.h * 4);
        buffer_handle_t imported = nullptr;
        if (count == 2) {
            // A regular file is never a metadata DMA-BUF or memfd.
            int saved = h->data[1];
            h->data[1] = open("/system/bin/probe", O_RDONLY | O_CLOEXEC);
            CHECK(h->data[1] >= 0 && api.importBuffer(h, &imported) != AIMAPPER_ERROR_NONE &&
                  !imported);
            close(h->data[1]);
            h->data[1] = saved;
        }
        CHECK(!api.importBuffer(h, &imported) && imported && imported != h &&
              imported->data[0] != h->data[0]);
        close(h->data[0]);
        int region = 1;
        if (count == 2) {
            CHECK(imported->data[1] != h->data[1]);
            close(h->data[1]);
            using Check = int (*)(const AIMapperV5*, buffer_handle_t, int, int, int, bool);
            auto check = reinterpret_cast<Check>(dlsym(load("metadata.so"), "check_metadata"));
            CHECK(check);
            region = check(&api, imported, p.w, p.h, p.stride, access("/heap", F_OK) == 0);
            CHECK(region >= 0);
        }
        CHECK(!holds(0) && holds(render) && !holds(render == 129 ? 128 : 129));
        void* v = nullptr;
        CHECK(api.lock(imported, kCpu, {0, 0, p.w + 1, p.h}, -1, &v) == AIMAPPER_ERROR_BAD_VALUE);
        AIMapper_Error rc = api.lock(imported, kCpu, {0, 0, p.w, p.h}, -1, &v);
        if (control) {
            // The unmodified dumb mapper can import PRIME on a render node,
            // but MAP_DUMB on that node must not succeed.
            CHECK(rc == AIMAPPER_ERROR_BAD_VALUE && !v && holds(128) && !holds(0));
            CHECK(!api.freeBuffer(imported));
            dprintf(1, "VKMS control: renderD128 imported 1024x600, valid lock rejected\n");
            CHECK(write(sock, "N", 1) == 1);
            _exit(0);
        }
        CHECK(rc == AIMAPPER_ERROR_NONE && v);
        auto pixels = static_cast<uint32_t*>(v);
        for (int y = 0; y < p.h; ++y)
            for (int x = 0; x < p.w; ++x) pixels[y * p.stride + x] = color(x, y);
        CHECK(!api.flushLockedBuffer(imported) && !api.rereadLockedBuffer(imported));
        int fence = -1;
        CHECK(!api.unlock(imported, &fence) && fence == -1);
        CHECK(!api.lock(imported, kRead, {0, 0, 0, 0}, -1, &v) && v);
        pixels = static_cast<uint32_t*>(v);
        for (int y = 0; y < p.h; ++y)
            for (int x = 0; x < p.w; ++x) CHECK(pixels[y * p.stride + x] == color(x, y));
        CHECK(!api.unlock(imported, &fence) && fence == -1 && !api.freeBuffer(imported));
        CHECK(!holds(0) && holds(render) && !holds(render == 129 ? 128 : 129));
        dprintf(1, "VKMS Mapper5 uid=10064 card0=EACCES renderD%u %dx%d CPU pixels verified\n",
                render, p.w, p.h);
        CHECK(write(sock, region ? "Y" : "R", 1) == 1);
    }
    if (!access("/camera", F_OK)) camera_frames(sock, &api, nullptr, nullptr, render);
    _exit(0);
}

extern "C" void _start() {
    CHECK(mkdir("/dev/dri", 0755) == 0 || errno == EEXIST);
    umask(0);
    CHECK(mknod("/dev/dri/card0", S_IFCHR | 0600, makedev(226, 0)) == 0);
    bool control = access("/control", F_OK) == 0;
    int count = access("/metadata", F_OK) == 0 ? 2 : 1;
    if (access("/heap", F_OK) == 0) {
        CHECK(mkdir("/dev/dma_heap", 0755) == 0);
        FILE* f = fopen("/sys/class/dma_heap/system/dev", "r");
        unsigned a, b;
        CHECK(f && fscanf(f, "%u:%u", &a, &b) == 2);
        fclose(f);
        CHECK(!mknod("/dev/dma_heap/system", S_IFCHR | 0444, makedev(a, b)));
    }
    // The control predates allocator role detection. Only expose the render
    // node after its producer has opened card0. Client sees both in all runs.
    bool rockchip = access("/vkms.ko", F_OK) == 0;
    if (rockchip) {
        struct stat card{}, peer{};
        CHECK(!stat("/sys/class/drm/card0/device", &card));
        int fd = open("/vkms.ko", O_RDONLY);
        CHECK(fd >= 0 && !syscall(__NR_finit_module, fd, "", 0) && !close(fd));
        CHECK(!stat("/sys/class/drm/renderD128/device", &peer));
        CHECK(card.st_dev == peer.st_dev && card.st_ino != peer.st_ino);
    }
    bool split = access("/split", F_OK) == 0;
    if (split) second_device();
    unsigned render = split ? 129 : 128;
    if (!control) {
        const char* node = split ? "/dev/dri/renderD129" : "/dev/dri/renderD128";
        CHECK(mknod(node, S_IFCHR | 0666, makedev(226, render)) == 0);
    }
    int s[2];
    CHECK(!socketpair(AF_UNIX, SOCK_SEQPACKET, 0, s));
    pid_t pid = fork();
    CHECK(pid >= 0);
    if (!pid) {
        close(s[0]);
        client(s[1], control, count, render);
    }
    close(s[1]);
    setprogname("android.hardware.graphics.allocator-service.minigbm");
    auto hal = static_cast<gralloc_module_t*>(
        dlsym(load("gralloc.minigbm.so"), HAL_MODULE_INFO_SYM_AS_STR));
    alloc_device_t* alloc = nullptr;
    CHECK(hal && !gralloc_open(&hal->common, &alloc) && alloc);
    CHECK(holds(0) && !holds(128) && !holds(129));
    if (control) CHECK(mknod("/dev/dri/renderD128", S_IFCHR | 0666, makedev(226, 128)) == 0);
    // Let deferred VKMS registration printk finish before the first
    // userspace marker on the shared serial console.
    if (rockchip || split) dprintf(1, "VKMS separate devices card0 renderD%u verified\n", render);
    CHECK(write(s[0], "R", 1) == 1);
    for (int n = 0; n < 2; ++n) {
        Packet p{};
        p.w = n ? 1 : 1024;
        p.h = n ? 1 : 600;
        buffer_handle_t h = nullptr;
        if (count == 2) {
            using Make = int (*)(int, int, int, buffer_handle_t*, int*);
            auto make = reinterpret_cast<Make>(dlsym(load("metadata.so"), "make_handle"));
            CHECK(make && !make(p.w, p.h, n ? kCpu : kSurface, &h, &p.stride));
        } else {
            CHECK(!alloc->alloc(alloc, p.w, p.h, HAL_PIXEL_FORMAT_RGBA_8888, n ? kCpu : kSurface,
                                &h, &p.stride));
        }
        CHECK(h && h->numFds == count && h->numInts > 0 && h->numInts < 200);
        p.bytes = sizeof(native_handle_t) + sizeof(int) * (h->numInts + count);
        memcpy(p.raw, h, p.bytes);
        transfer(s[0], p, true, count);
        char ok;
        CHECK(read(s[0], &ok, 1) == 1);
        if (control) {
            CHECK(ok == 'N' && !alloc->free(alloc, h));
            break;
        }
        CHECK(ok == 'Y' || (count == 2 && ok == 'R'));
        if (count == 2) {
            using Confirm = int (*)(buffer_handle_t, int, bool);
            auto confirm =
                reinterpret_cast<Confirm>(dlsym(load("metadata.so"), "confirm_metadata"));
            CHECK(confirm && !confirm(h, p.w, ok == 'Y'));
            dprintf(1, "META producer verified SRGB %dx%d\n", p.w, p.h);
        }
        void* v = nullptr;
        CHECK(!hal->lock(hal, h, kRead, 0, 0, p.w, p.h, &v) && v);
        auto pixels = static_cast<uint32_t*>(v);
        for (int y = 0; y < p.h; ++y)
            for (int x = 0; x < p.w; ++x) CHECK(pixels[y * p.stride + x] == color(x, y));
        CHECK(!hal->unlock(hal, h) && !alloc->free(alloc, h));
        dprintf(1, "VKMS card0 readback confirmed %dx%d pixels=%d\n", p.w, p.h, p.w * p.h);
    }
    if (!access("/camera", F_OK)) camera_frames(s[0], nullptr, hal, alloc, render);
    int status;
    CHECK(waitpid(pid, &status, 0) == pid && status == 0);
    dprintf(1, "VKMS %s PASS\n", control ? "control" : "mapper");
    _exit(0);
}
