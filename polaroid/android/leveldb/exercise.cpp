// Compile the patched methods with synthetic, independently failing stores.
#include <atomic>
#include <barrier>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <sstream>
#include <cerrno>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <pthread.h>
#include <string>
#include <thread>
#include <time.h>

constexpr char PRIMARY_VOLUME_PREFIX[] = "/storage/emulated";
constexpr char VOLUME_INTERNAL[] = "internal";
constexpr char VOLUME_EXTERNAL_PRIMARY[] = "external_primary";
constexpr char OWNERSHIP_RELATION[] = "ownership";
const std::string MY_USER_ID_STRING = "0";
namespace android::base {
bool StartsWith(const std::string& path, const char* prefix) { return path.starts_with(prefix); }
}

#ifdef REAL_LEVELDB
#include <leveldb/db.h>
#ifdef TEST_SYNC
#include <leveldb/env.h>
int syncReports;
#endif
#else
const auto caller = std::this_thread::get_id();
int launchFailures, launches, joins;
std::atomic<int> alive, calls;
std::string fail;
std::barrier<>* gate;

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

#endif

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
#ifndef REAL_LEVELDB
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

#endif

struct FuseDaemon {
    State* fuse;
    bool CheckLevelDbConnection(const std::string& name) {
        return fuse->level_db_connection_map.contains(name);
    }
#if defined(TEST_JNI) || defined(REAL_LEVELDB)
    bool SetupLevelDbInstances();
#else
    void SetupLevelDbInstances();
#endif
    void SetupLevelDbConnection(const std::string&);
#ifdef FIXED_PUBLIC
    bool SetupPublicVolumeLevelDbInstance(const std::string&);
#else
    void SetupPublicVolumeLevelDbInstance(const std::string&);
#endif
};

#ifndef REAL_LEVELDB
std::string timing;
#ifdef TEST_CPU
std::string cpuTiming;
int clockFault;
int testClock(clockid_t id, timespec* ts) {
    assert(id == CLOCK_THREAD_CPUTIME_ID);
    static thread_local bool second = false;
    second = !second;
    if (clockFault == (second ? 1 : 2)) return -1;
    ts->tv_sec = second ? 10 : 11;
    ts->tv_nsec = second ? 999999000 : 17000;
    return 0;
}
#define clock_gettime testClock
#endif
#endif
struct Log : std::ostringstream {
    ~Log() {
#ifdef TEST_SYNC
        if (str().starts_with("Leveldb connection sync")) {
            long long a, b, c;
            int end = 0;
            assert(sscanf(str().c_str(),
                          "Leveldb connection sync us internal=%lld external=%lld ownership=%lld%n",
                          &a, &b, &c, &end) == 3);
            assert(static_cast<size_t>(end) == str().size() && a > 0 && b > 0 && c > 0);
            ++syncReports;
        }
#endif
#ifndef REAL_LEVELDB
#ifdef TEST_CPU
        if (str().starts_with("Leveldb connection cpu")) {
            assert(std::this_thread::get_id() == caller && !timing.empty() && cpuTiming.empty());
            cpuTiming = str();
        }
#endif
        if (str().starts_with("Leveldb connection timing")) {
            assert(std::this_thread::get_id() == caller && timing.empty());
            timing = str();
        }
#endif
    }
};
#define LOG(level) Log{}
#define CHECK(condition) assert(condition)
#ifndef REAL_LEVELDB
#define pthread_create create
#define pthread_join join
#endif
#include "open.inc"
#undef clock_gettime

#ifdef REAL_LEVELDB
int main() {
#ifdef TEST_SYNC
    struct Failure final : leveldb::WritableFile {
        leveldb::Status Append(const leveldb::Slice&) override { return leveldb::Status::OK(); }
        leveldb::Status Flush() override { return leveldb::Status::OK(); }
        leveldb::Status Close() override { return leveldb::Status::OK(); }
        leveldb::Status Sync() override {
            std::this_thread::sleep_for(std::chrono::milliseconds(2));
            return leveldb::Status::IOError("injected");
        }
    };
    OpenSyncFile file(new Failure);
    std::chrono::steady_clock::duration measured{};
    currentSync = &measured;
    std::thread other([&] { assert(!currentSync && file.Sync().IsIOError()); });
    other.join();
    assert(measured.count() == 0 && file.Sync().IsIOError());
    assert(measured >= std::chrono::milliseconds(2));
    currentSync = nullptr;
    auto saved = measured;
    assert(file.Sync().IsIOError() && saved == measured);
#endif
    // Check parallel creates and cached reuse, then reopen each real store.
    for (bool reopen : {false, true}) {
        State state;
        FuseDaemon consumer{&state};
        assert(consumer.SetupLevelDbInstances());
        const auto initial = state.level_db_connection_map;
        assert(initial.size() == 3 && consumer.SetupLevelDbInstances());
        assert(initial == state.level_db_connection_map);
#ifdef TEST_SYNC
        assert(!currentSync && syncReports == (reopen ? 2 : 1));
#endif
        for (auto name : {VOLUME_INTERNAL, VOLUME_EXTERNAL_PRIMARY, OWNERSHIP_RELATION}) {
            auto* store = initial.at(name);
            if (!reopen) {
                leveldb::WriteOptions write;
                write.sync = true;
                assert(store->Put(write, "key", name).ok());
            }
            std::string value;
            assert(store->Get({}, "key", &value).ok() && value == name);
        }
    }
    std::cout << "PASS three primary stores, cached handles and persistent independent data\n";
    // A competing daemon holds the lock for one card only.
    {
        State state;
        FuseDaemon consumer{&state};
        assert(consumer.SetupPublicVolumeLevelDbInstance("first"));
        auto& handles = state.level_db_connection_map;
        auto* first = handles.at("first");
        leveldb::WriteOptions write;
        write.sync = true;
        assert(first->Put(write, "key", "first").ok());
        {
            State owner;
            FuseDaemon other{&owner};
            assert(other.SetupPublicVolumeLevelDbInstance("second"));
            assert(!consumer.SetupPublicVolumeLevelDbInstance("second"));
            assert(handles.size() == 1 && handles.at("first") == first);
        }
        assert(consumer.SetupPublicVolumeLevelDbInstance("second"));
        auto* second = handles.at("second");
        assert(consumer.SetupPublicVolumeLevelDbInstance("second"));
        assert(handles.at("second") == second && handles.at("first") == first);
        assert(second->Put(write, "key", "second").ok());
    }
    State reopened;
    FuseDaemon daemon{&reopened};
    for (auto name : {"first", "second"}) {
        assert(daemon.SetupPublicVolumeLevelDbInstance(name));
        std::string value;
        assert(reopened.level_db_connection_map.at(name)->Get({}, "key", &value).ok());
        assert(value == name);
    }
#ifdef TEST_SYNC
    assert(!currentSync && syncReports == 2);
    std::cout << "PASS Sync timing, thread isolation, error propagation and cached reuse\n";
#endif
    std::cout << "PASS LevelDB lock contention, retry and independent data after reopen\n";
}
#else
#ifdef TEST_JNI
#include <jni.h>
#ifdef TEST_PUBLIC
#include <nativehelper/scoped_utf_chars.h>
#endif
namespace fuse { using ::FuseDaemon; }
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-parameter"
#include "bridge.inc"
#pragma GCC diagnostic pop

void checkException(JNIEnv* env, bool failure) {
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

void setup(FuseDaemon& daemon, JNIEnv* env, bool failure) {
    com_android_providers_media_FuseDaemon_setup_volume_db_backup(
            env, nullptr, reinterpret_cast<jlong>(&daemon));
    checkException(env, failure);
}

#ifdef TEST_PUBLIC
void setupCard(FuseDaemon& daemon, JNIEnv* env, const char* name, bool failure) {
    auto volume = env->NewStringUTF(name);
    assert(volume != nullptr);
    com_android_providers_media_FuseDaemon_setup_public_volume_db_backup(
            env, nullptr, reinterpret_cast<jlong>(&daemon), volume);
    checkException(env, failure);
    env->DeleteLocalRef(volume);
}
#endif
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
    auto checkTiming = [](const std::string& retry) {
        long long batch, internal, external, ownership;
        int end = 0;
        assert(sscanf(timing.c_str(), "Leveldb connection timing us batch=%lld internal=%lld external=%lld ownership=%lld%n",
                      &batch, &internal, &external, &ownership, &end) == 4);
        assert(static_cast<size_t>(end) == timing.size() && batch >= 0);
        auto check = [&](const char* name, long long us) {
            if (retry.empty() || retry == name) assert(us >= 0 && us <= batch);
            else assert(us == -1);
        };
        check(VOLUME_INTERNAL, internal);
        check(VOLUME_EXTERNAL_PRIMARY, external);
        check(OWNERSHIP_RELATION, ownership);
#ifdef TEST_CPU
        if (retry.empty() && !clockFault) {
            assert(cpuTiming == "Leveldb connection cpu us internal=18 external=18 ownership=18");
        } else {
            assert(cpuTiming.empty());
        }
        cpuTiming.clear();
#endif
        timing.clear();
    };
    checkTiming("");
    auto& dbs = state.level_db_connection_map;
    assert(launches == 2 && joins == 2 - !!(mask & 1) - !!(mask & 2));
    assert(calls == 3 && alive == (error.empty() ? 3 : 2));
    assert(dbs.size() == static_cast<size_t>(alive.load()));
    if (!error.empty()) assert(!dbs.contains(error));
    auto previous = dbs;
    fail.clear();
    setup(daemon, env, false);
    setup(daemon, env, false);
    if (!error.empty()) checkTiming(error);
    assert(timing.empty());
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
#ifdef TEST_CPU
    for (int fault : {1, 2}) {
        clockFault = fault;
        exercise(0, "", env);
    }
    clockFault = 0;
    std::cout << "PASS CPU clocks, second boundary and unavailable start/end readings\n";
#endif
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
#ifdef TEST_PUBLIC
    auto& dbs = state.level_db_connection_map;
    auto* cached = dbs.at("card");
    fail = "second";
#ifdef FIXED_PUBLIC
    setupCard(daemon, env, "second", true);
    std::cout << "PASS public open failure propagated as IOException\n";
#else
    setupCard(daemon, env, "second", false);
    std::cout << "Reproduced missing public store with no exception\n";
#endif
    assert(calls == 2 && alive == 1 && !dbs.contains("second"));
    fail.clear();
    setupCard(daemon, env, "second", false);
    setupCard(daemon, env, "second", false);
    setupCard(daemon, env, "card", false);
    assert(calls == 3 && alive == 2 && dbs.at("card") == cached);
    assert(dbs.at("second")->name == "second" && !launches);
#endif
    assert(timing.empty());
    std::cout << "PASS 16 launch/open combinations, retry, cached handles and public volume\n";
}
#endif
