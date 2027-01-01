// Run each scenario in a separate process with a private working directory.
#include <leveldb/db.h>
#include <leveldb/env.h>
#include <cassert>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <string>

using namespace leveldb;

struct File final : WritableFile {
    std::unique_ptr<WritableFile> file;
    int& syncs;
    const std::string mode;
    File(WritableFile* raw, int& count, const std::string& action) : file(raw), syncs(count), mode(action) {}
    Status Append(const Slice& data) override {
        auto status = file->Append(data);
        if (mode == "partial" && status.ok()) {
            // Persist only the physical record header, then lose the process.
            assert(data.size() == 7 && file->Sync().ok());
            std::_Exit(77);
        }
        return status;
    }
    Status Close() override { return file->Close(); }
    Status Flush() override { return file->Flush(); }
    Status Sync() override {
        ++syncs;
        if (mode == "snapshot" || mode == "before") {
            // Capture the bytes offered to the OS before the selected Sync.
            assert(syncs == (mode == "before" ? 1 : 2) && file->Flush().ok());
            std::_Exit(78);
        }
        if (mode == "fail" || mode == "sync-error") return Status::IOError("injected manifest sync failure");
        return file->Sync();
    }
};

struct Trace final : EnvWrapper {
    const std::string mode;
    int current = 0, manifests = 0, appends = 0, syncs = 0;
    explicit Trace(const std::string& action) : EnvWrapper(Env::Default()), mode(action) {}

    Status RenameFile(const std::string& from, const std::string& to) override {
        if (to.ends_with("/CURRENT")) {
            ++current;
            if (mode == "rename-error") return Status::IOError("injected CURRENT rename failure");
        }
        return target()->RenameFile(from, to);
    }
    Status NewWritableFile(const std::string& path, WritableFile** out) override {
        auto status = target()->NewWritableFile(path, out);
        if (status.ok() && path.find("/MANIFEST-") != std::string::npos) {
            ++manifests;
            const bool interrupt = (manifests == 2 && mode == "snapshot") ||
                                   (manifests == 1 && (mode == "before" || mode == "sync-error"));
            *out = new File(*out, syncs, interrupt ? mode : "new");
        }
        return status;
    }
    Status NewAppendableFile(const std::string& path, WritableFile** out) override {
        assert(path.find("/MANIFEST-") != std::string::npos);  // Never reuse a WAL.
        ++appends;
        if (mode == "fallback") {
            *out = nullptr;
            return Status::IOError("no append support");
        }
        auto status = target()->NewAppendableFile(path, out);
        if (status.ok()) *out = new File(*out, syncs, mode);
        return status;
    }
};

int main(int argc, char** argv) {
    assert(argc == 3);
    const std::string mode = argv[1];
    Trace trace(mode);
    Options options;
    options.env = &trace;
    options.create_if_missing = mode != "read" && mode != "retry" && mode != "corrupt";
    options.paranoid_checks = true;
    DB* raw = nullptr;
    auto status = DB::Open(options, argv[2], &raw);
    std::unique_ptr<DB> db(raw);
    std::cout << mode << " CURRENT=" << trace.current << " manifest=" << trace.manifests
              << " append=" << trace.appends << " manifestSync=" << trace.syncs << std::endl;
    if (mode == "fail") {
        assert(status.IsIOError() && !db && trace.syncs == 2 && trace.appends == 1);
        return 0;
    }
    if (mode == "sync-error" || mode == "rename-error") {
        assert(status.IsIOError() && !db && trace.syncs == 1 && trace.manifests == 1);
        assert(trace.current == (mode == "rename-error" ? 1 : 0));
        return 0;
    }
    if (mode == "corrupt") {
        assert(status.IsCorruption() && !db && trace.current == 0);
        return 0;
    }
    assert(status.ok() && db);
    if (!options.create_if_missing) {
        assert(trace.appends == 0 && trace.current == 1);
        std::string value;
        if (mode == "read") {
            assert(db->Get({}, "key", &value).ok() && value == argv[2]);
            return 0;
        }
        assert(db->Get({}, "key", &value).IsNotFound());
    } else if (mode == "initial") {
        assert(trace.manifests == 1 && trace.current == 1 && trace.syncs == 1 && trace.appends == 0);
    } else {
        if (mode == "replay") {
            std::string value;
            assert(db->Get({}, "key", &value).ok() && value == argv[2]);
            return 0;
        }
        const int expected = mode == "fresh" ? 1 : 2;
        assert(trace.manifests == expected && trace.current == expected && trace.syncs == 2);
        assert(trace.appends == (mode == "stock" ? 0 : 1));
    }
    WriteOptions write;
    write.sync = true;
    assert(db->Put(write, "key", argv[2]).ok());
    std::_Exit(0);  // Simulate process loss after acknowledged write, without DB teardown.
}
