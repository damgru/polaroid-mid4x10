#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <sstream>
#include <sys/types.h>
#include <vector>

#include "helper.cc"

struct Source {
    ssize_t available;
    int polls = 0, reads = 0;

    ssize_t availableToRead() {
        ++polls;
        return available;
    }

    ssize_t read(void*, size_t frames) {
        ++reads;
        return std::min<ssize_t>(available, frames);
    }
};

static void checkRead(int initial, int readyUs, int stopUs, int budgetUs,
                      int expected, int elapsedUs) {
    Source source{initial};
    int64_t now = 0;
    auto sleep = [&](int64_t us) {
        assert(us > 0 && us <= 2000);
        now += us;
        if (now >= readyUs) source.available = 4096;
    };
    const auto count = readWithDeadline(
            source, nullptr, 4096, budgetUs * 1000LL,
            [&] { return now < stopUs; }, [&] { return now * 1000; }, sleep);
    assert(count == expected && now == elapsedUs && source.reads == 1);
    if (!budgetUs) assert(!source.polls);
}

constexpr size_t mBufferSizeFrames = 4096;
constexpr size_t mFrameSizeBytes = 4;
static const std::vector<char> buffer(mBufferSizeFrames * mFrameSizeBytes);

struct Sink {
    size_t prefix, sent = 0, calls = 0;

    ssize_t write(const void* ptr, size_t count) {
        assert(ptr == buffer.data() + sent * mFrameSizeBytes);
        assert(count == mBufferSizeFrames - sent);
        ++calls;
        if (calls == 2) return 0;  // Full pipe, retry the same unconsumed suffix.
        const size_t frames = calls == 1 ? prefix : count;
        sent += frames;
        return frames;
    }
};

#define LOG(level) std::ostringstream()
static void push(Sink& sink, bool mIoThreadIsRunning) {
    Sink* mSinks[] = {&sink};
    const size_t idx = 0;
    int sleeps = 0;
    auto usleep = [&](int us) {
        ++sleeps;
        assert(us == 1000 && sleeps == 1);
    };
#include "writer.inc"
    assert(sleeps == 1);
}

int main() {
    checkRead(4096, 0, 500000, 464000, 4096, 0);
    checkRead(0, 100000, 500000, 464000, 4096, 100000);
    checkRead(128, 500000, 500000, 464141, 128, 464141);
    checkRead(0, 500000, 500000, 464141, 0, 464141);
    checkRead(0, 10000, 4000, 464000, 0, 4000);
    checkRead(-1, 500000, 500000, 464000, -1, 0);
    checkRead(123, 500000, 500000, 0, 123, 0);

    for (size_t n = 1; n < mBufferSizeFrames; ++n) {
        Sink sink{n};
        push(sink, true);
        assert(sink.calls == 3 && sink.sent == mBufferSizeFrames);
    }
    Sink stopped{1};
    push(stopped, false);
    assert(stopped.calls == 0);
    puts("Input deadline, shutdown and all 4095 short pipe writes passed");
}
