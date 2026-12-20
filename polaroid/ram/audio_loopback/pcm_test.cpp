#include <cassert>
#include <cerrno>
#include <cstdio>
#include <initializer_list>
#include <sstream>

struct alsa_device_proxy {
    void* pcm;
    unsigned frame_size;
    unsigned transferred;
};
#define LOG(level) std::ostringstream()
#include "helper.cc"

static void check(std::initializer_list<int> results, int expected, unsigned accepted) {
    char input[4096 * 4] = {};
    alsa_device_proxy proxy{input, 4, 17};
    unsigned offset = 0;
    auto next = results.begin();
    auto write = [&](void* pcm, const char* data, unsigned count) {
        assert(pcm == input && data == input + offset * 4 && count == 4096 - offset);
        assert(next != results.end());
        int n = *next++;
        if (n > 0 && static_cast<unsigned>(n) <= count) offset += n;
        return n;
    };
    assert(writeFrames(&proxy, input, 4096, 3, write) == expected);
    assert(next == results.end() && offset == accepted && proxy.transferred == 17 + accepted);
}

int main() {
    check({4096}, 0, 4096);
    for (int n = 1; n < 4096; ++n) check({n, 4096 - n}, 0, 4096);
    check({3080, 1, 1015}, 0, 4096);
    check({3080, -EAGAIN, 1016}, 0, 4096);
    check({3080, -EIO, 1016}, 0, 4096);
    check({3080, -EPIPE}, -EPIPE, 3080);
    check({3080, 1, 1}, -EIO, 3082);
    check({0, 0, 0}, -EIO, 0);
    check({4097}, -EIO, 0);
    puts("PCM offsets passed for all 4095 short prefixes, retries, errors and accounting");
}
