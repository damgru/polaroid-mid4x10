// Host-only harness. Real directory traversal, simulated Android UIDs and ioctls.
#include <android-base/unique_fd.h>
#include <cassert>
#include <filesystem>
#include <linux/fs.h>
#include <sstream>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <vector>

namespace fs = std::filesystem;
using namespace android;
constexpr int AID_MEDIA_RW = 1023;
constexpr int PROJECT_ID_EXT_DEFAULT = 1000;
static std::string device = "mid4x10";
namespace android::base {
std::string GetProperty(const std::string&, const std::string&) { return device; }
}

static std::vector<unsigned> writes;
static unsigned current, flags;
static int reads;
static bool wrongOwner, wrongDevice, failGet, failSet;
static int fakeOpen(const char* path, int mode) {
    assert(std::string(path) == "/data/media" || std::string(path) == "root");
    return open("root", mode);
}
static int fakeStat(int fd, struct stat* st) {
    if (fstat(fd, st) != 0) return -1;
    st->st_uid = wrongOwner ? 12345 : AID_MEDIA_RW;
    if (wrongDevice && !(fcntl(fd, F_GETFL) & O_PATH)) ++st->st_dev;
    return 0;
}
static int fakeIoctl(int fd, unsigned long op, struct fsxattr* value) {
    assert(fcntl(fd, F_GETFD) & FD_CLOEXEC);
    if (op == FS_IOC_FSGETXATTR) {
        ++reads;
        if (failGet) return -1;
        *value = {};
        value->fsx_xflags = flags;
        value->fsx_projid = current;
        value->fsx_extsize = 8192;
        return 0;
    }
    assert(op == FS_IOC_FSSETXATTR && value->fsx_xflags == flags && value->fsx_extsize == 8192);
    writes.push_back(value->fsx_projid);
    return failSet ? -1 : 0;
}
using jboolean = bool;
using jlong = int64_t;
using jobject = void*;
using JNIEnv = void;
using jstring = const char*;
constexpr bool JNI_TRUE = true, JNI_FALSE = false;
static bool IsSdcardfsUsed() { return false; }
struct ScopedUtfChars {
    const char* path;
    ScopedUtfChars(JNIEnv*, jstring p) : path(p) {}
    const char* c_str() const { return path; }
};

#define LOG(level) std::ostringstream()
#define PLOG(level) std::ostringstream()
#define open fakeOpen
#define fstat fakeStat
#define ioctl fakeIoctl
#include "prepare.inc"
#include "quota.inc"
#undef ioctl
#undef fstat
#undef open

static void mountTest(bool mUseSdcardFs = false, int user_id = 0,
                      std::string volumeRoot = "/data/media/0") {
    writes.clear();
    reads = 0;
#include "mount.inc"
}

int main() {
    fs::create_directories("root/0/Android/media");
    fs::create_directories("root/0/Android/data");
    fs::create_directories("root/0/Android/obb");
    mountTest();
    assert(reads == 3 && writes == std::vector<unsigned>({1000, 1000, 1000}));
    current = 1000;
    mountTest();
    assert(reads == 3 && writes.empty());
    current = 10123;
    mountTest();
    assert(reads == 1 && writes.empty());
    current = 0;
    flags = FS_XFLAG_PROJINHERIT;
    mountTest();
    assert(reads == 1 && writes.empty());
    flags = 0;
    for (bool* condition : {&wrongOwner, &wrongDevice, &failGet}) {
        *condition = true;
        mountTest();
        assert(writes.empty());
        *condition = false;
    }
    failSet = true;
    mountTest();
    assert(reads == 1 && writes.size() == 1);
    failSet = false;
    mountTest(true);
    assert(reads == 0);
    mountTest(false, 10);
    assert(reads == 0);
    mountTest(false, 0, "/mnt/expand/other/media/0");
    assert(reads == 0);
    device = "other";
    mountTest();
    assert(reads == 0);
    device = "mid4x10";
    fs::rename("root/0/Android", "root/0/other");
    fs::create_directory_symlink("other", "root/0/Android");
    mountTest();
    assert(reads == 1 && writes.size() == 1);

    auto set = [](jlong id) {
        writes.clear();
        return android_os_storage_StorageManager_setQuotaProjectId(nullptr, nullptr, "root", id);
    };
    current = 1000;
    failSet = true;
    assert(set(1000) && writes.empty());
    assert(!set(1001) && writes == std::vector<unsigned>({1001}));
    failSet = false;
    assert(set(1003) && writes == std::vector<unsigned>({1003}));
    failGet = true;
    assert(!set(1000) && writes.empty());
}
