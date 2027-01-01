// Compile the patched methods with synthetic, independently failing stores.
#include <atomic>
#include <barrier>
#include <cassert>
#include <cerrno>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <pthread.h>
#include <string>
#include <thread>

constexpr char PRIMARY_VOLUME_PREFIX[] = "/storage/emulated";
constexpr char VOLUME_INTERNAL[] = "internal";
constexpr char VOLUME_EXTERNAL_PRIMARY[] = "external_primary";
constexpr char OWNERSHIP_RELATION[] = "ownership";
const std::string MY_USER_ID_STRING = "0";
const auto caller = std::this_thread::get_id();
int launchFailures, launches, joins;
std::atomic<int> alive, calls;
std::string fail;
std::barrier<>* gate;

namespace android::base {
bool StartsWith(const std::string& path, const char* prefix) { return path.starts_with(prefix); }
}

namespace leveldb {
struct Options { bool create_if_missing = false; };
struct Status {
    bool success;
    bool ok() const { return success; }
    std::string ToString() const { return "injected"; }
};
struct DB {
    std::string name;
    explicit DB(std::string n) : name(std::move(n)) { ++alive; }
    ~DB() { --alive; }
    static Status Open(const Options&, const std::string&, DB**);
};
}

struct State {
    State* root = this;
    std::string path = "/storage/emulated/0";
    std::string GetIoPath() const { return path; }
    std::recursive_mutex level_db_mutex;
    std::map<std::string, leveldb::DB*> level_db_connection_map;
    ~State() {
        for (auto& [name, db] : level_db_connection_map) delete db;
    }
};
State* active;
leveldb::Status leveldb::DB::Open(const Options& options, const std::string& path, DB** db) {
    const std::string prefix = "/data/media/0/.transforms/recovery/leveldb-";
    assert(options.create_if_missing && path.starts_with(prefix));
    if (std::this_thread::get_id() != caller) assert(!active->level_db_mutex.try_lock());
    ++calls;
    if (gate) gate->arrive_and_wait();
    *db = new DB(path.substr(prefix.size()));
    return {(*db)->name != fail};
}

int create(pthread_t* t, const pthread_attr_t* attr, void* (*run)(void*), void* arg) {
    assert(std::this_thread::get_id() == caller && launches < 2);
    if ((1 << launches++) & launchFailures) return EAGAIN;
    return pthread_create(t, attr, run, arg);
}

int join(pthread_t t, void** result) {
    assert(std::this_thread::get_id() == caller);
    assert(active->level_db_connection_map.empty());
    ++joins;
    return pthread_join(t, result);
}

struct FuseDaemon {
    State* fuse;
    bool CheckLevelDbConnection(const std::string& name) {
        return fuse->level_db_connection_map.contains(name);
    }
#ifdef TEST_JNI
    bool SetupLevelDbInstances();
#else
    void SetupLevelDbInstances();
#endif
    void SetupLevelDbConnection(const std::string&);
    void SetupPublicVolumeLevelDbInstance(const std::string&);
};

struct Log {
    template <class T> Log& operator<<(const T&) { return *this; }
};
#define LOG(level) Log{}
#define CHECK(condition) assert(condition)
#define pthread_create create
#define pthread_join join
#include "open.inc"

#ifdef TEST_JNI
#include <jni.h>
namespace fuse { using ::FuseDaemon; }
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-parameter"
#include "bridge.inc"
#pragma GCC diagnostic pop

void setup(FuseDaemon& daemon, JNIEnv* env, bool failure) {
    com_android_providers_media_FuseDaemon_setup_volume_db_backup(
            env, nullptr, reinterpret_cast<jlong>(&daemon));
    assert(env->ExceptionCheck() == failure);
    if (failure) {
        auto exception = env->ExceptionOccurred();
        env->ExceptionClear();
        auto type = env->FindClass("java/io/IOException");
        assert(type && env->IsInstanceOf(exception, type));
        env->DeleteLocalRef(type);
        env->DeleteLocalRef(exception);
    }
}
#else
using JNIEnv = void;
void setup(FuseDaemon& daemon, JNIEnv*, bool) { daemon.SetupLevelDbInstances(); }
#endif

void exercise(int mask, const std::string& error, JNIEnv* env) {
    assert(alive == 0);
    calls = launches = joins = 0;
    launchFailures = mask;
    fail = error;
    State state;
    active = &state;
    FuseDaemon daemon{active};
    // Require all three opens to overlap when both launches succeed.
    std::barrier rendezvous(3);
    gate = mask == 0 ? &rendezvous : nullptr;
    setup(daemon, env, !error.empty());
    gate = nullptr;
    auto& dbs = state.level_db_connection_map;
    assert(launches == 2 && joins == 2 - !!(mask & 1) - !!(mask & 2));
    assert(calls == 3 && alive == (error.empty() ? 3 : 2));
    assert(dbs.size() == static_cast<size_t>(alive.load()));
    if (!error.empty()) assert(!dbs.contains(error));
    auto previous = dbs;
    fail.clear();
    setup(daemon, env, false);
    setup(daemon, env, false);
    assert(calls == (error.empty() ? 3 : 4) && launches == 2);
    for (auto& [name, db] : previous) assert(dbs.at(name) == db);
    for (auto name : {VOLUME_INTERNAL, VOLUME_EXTERNAL_PRIMARY, OWNERSHIP_RELATION}) {
        assert(dbs.at(name)->name == name);
    }
}

#ifdef TEST_JNI
extern "C" JNIEXPORT void JNICALL Java_Recovery_run(JNIEnv* env, jclass) {
#else
int main() {
    JNIEnv* env = nullptr;
#endif
    for (int mask = 0; mask < 4; ++mask) {
        for (auto name : {"", VOLUME_INTERNAL, VOLUME_EXTERNAL_PRIMARY, OWNERSHIP_RELATION}) {
            exercise(mask, name, env);
        }
    }
    assert(alive == 0);
    State state;
    active = &state;
    state.path = "/storage/card";
    calls = launches = 0;
    FuseDaemon daemon{active};
    setup(daemon, env, false);
    assert(!calls && !launches);
    daemon.SetupPublicVolumeLevelDbInstance("card");
    daemon.SetupPublicVolumeLevelDbInstance("card");
    assert(calls == 1 && !launches && state.level_db_connection_map.at("card")->name == "card");
    std::cout << "PASS 16 launch/open combinations, retry, cached handles and public volume\n";
}
