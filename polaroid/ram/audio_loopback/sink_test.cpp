#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>
#include <algorithm>
#include <sys/types.h>
#include "helper.cc"
struct Sink {
    std::vector<ssize_t> plan;
    const char* data;
    size_t max, done = 0, calls = 0;
    ssize_t write(const void* ptr, size_t count) {
        assert(ptr == data + 4 * done && count == max - done);
        const auto n = calls < plan.size() ? plan[calls] : 0;
        calls++;
        if (n > 0) done += n;
        return n;
    }
};
static void test(std::vector<ssize_t> sequence, int64_t budget, int64_t stopAt, ssize_t expect,
                 size_t calls, int64_t elapsed) {
    char input[4096 * 4] = {};
    Sink sink = {sequence, input, 4096};
    int64_t now = 0;
    const auto ret = writeWithDeadline(
        sink, input, 4096, 4, budget, [&] { return now < stopAt; }, [&] { return now; },
        [&](int64_t us) {
            assert(us > 0 && us <= 1000);
            now += us * 1000;
        });
    assert(ret == expect && sink.calls == calls && now == elapsed);
}
int main() {
    constexpr int64_t ms = 1000000, cap = 200 * ms, never = cap + ms;
    test({4096}, cap, never, 4096, 1, 0);
    test({0, 4096}, 0, never, 0, 1, 0);
    test({1024, 0, 2048, 1024}, cap, never, 4096, 4, 3 * ms);
    test({0}, cap, never, 0, 200, cap);
    test({1}, cap, never, 1, 200, cap);
    test({0, 4096}, cap, 0, 0, 1, 0);
    test({0, 4096}, cap, ms, 0, 1, ms);
    test({-12}, cap, never, -12, 1, 0);
    test({2048, -12}, cap, never, -12, 2, ms);
    test({512}, 2500000, never, 512, 3, 2500000);
    std::vector<ssize_t> late(190, 0);
    late.push_back(4096);
    test(late, cap, never, 4096, 191, 190 * ms);
    puts(
        "11 sink tests passed: sequence, partial writes, timeout, stop, errors, async bypass, late "
        "drain");
}
