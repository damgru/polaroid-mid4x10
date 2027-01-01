// Exercise the patched AOSP HAL with a local management socket, no radio.
#include <cassert>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <initializer_list>
#include <poll.h>
#include <sys/socket.h>
#include <thread>
#include <unistd.h>
#include "net_bluetooth_mgmt.h"

using aidl::android::hardware::bluetooth::impl::NetBluetoothMgmt;

static int channel[2];
static int assigned;
static int client;

// Faults are injected on the HAL thread only, never on the peer.
static thread_local int write_count;
static thread_local int fail_write;
static thread_local bool interrupt_read;

extern "C" ssize_t __real_write(int, const void*, size_t);
extern "C" ssize_t __real_read(int, void*, size_t);

extern "C" ssize_t __wrap_write(int fd, const void* data, size_t size) {
    if (++write_count == fail_write) {
        errno = fail_write == 1 ? EINTR : EIO;
        return -1;
    }
    return __real_write(fd, data, size);
}

extern "C" ssize_t __wrap_read(int fd, void* data, size_t size) {
    if (interrupt_read) {
        interrupt_read = false;
        errno = EINTR;
        return -1;
    }
    return __real_read(fd, data, size);
}

extern "C" int __wrap_open(const char* path, int, ...) {
    assert(!strcmp(path, "/dev/rfkill"));
    return -1;
}

extern "C" int __wrap_socket(int domain, int type, int protocol) {
    assert(domain == AF_BLUETOOTH && type == SOCK_RAW && protocol == 1);
    return dup(channel[0]);
}

extern "C" int __wrap_bind(int fd, const sockaddr* addr, socklen_t len) {
    uint16_t fields[3];
    assert(len == sizeof(fields));
    memcpy(fields, addr, len);
    assert(fields[0] == AF_BLUETOOTH);
    if (fields[2] == 3) {
        assert(fields[1] == 0xffff);
    } else {
        assert(fields[2] == 1);
        assigned = fields[1];
        client = fd;
    }
    return 0;
}

static void expect_query() {
    uint16_t data[4];
    assert(read(channel[1], data, sizeof(data)) == 6);
    assert(data[0] == 3 && data[1] == 0xffff && data[2] == 0);
}

static void reply(std::initializer_list<uint8_t> bytes) {
    assert(write(channel[1], bytes.begin(), bytes.size()) == ssize_t(bytes.size()));
}

static void scenario(int expected, void (*peer)(), int fault = 0) {
    write_count = 0;
    fail_write = fault;
    interrupt_read = fault == 1;
    assert(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, channel) == 0);
    assigned = client = -1;
    std::thread controller(peer);
    {
        NetBluetoothMgmt hal;
        int result = hal.openHci(1);
        assert(result == client && assigned == expected);
    }
    controller.join();
    close(channel[0]);
    close(channel[1]);
}

int main() {
    scenario(1, [] {
        expect_query();
        // Empty Read Index List response followed by an unrelated event.
        reply({1,0,255,255,5,0,3,0,0,0,0});
        reply({4,0,0,0,0,0});
        pollfd p{channel[1], POLLIN, 0};
        assert(poll(&p, 1, 100) == 0);
        reply({4,0,1,0,0,0});
    });
    scenario(2, [] {
        expect_query();
        reply({1,0,255,255,5,0,3,0,0,0,0});
        expect_query();  // Timeout recovers a missed Index Added.
        reply({1,0,255,255,7,0,3,0,0,1,0,2,0});
    });
    scenario(1, [] {
        expect_query();
        // Prefer exact match even if a larger controller came first.
        reply({1,0,255,255,9,0,3,0,0,2,0,2,0,1,0});
    });
    scenario(-1, [] {
        expect_query();
        assert(shutdown(channel[1], SHUT_WR) == 0);
    });
    scenario(-1, [] {
        expect_query();
        // If the refresh fails, the last poll result (zero) is not hci0.
        reply({1,0,255,255,5,0,3,0,0,0,0});
    }, 2);
    scenario(1, [] {
        expect_query();
        reply({4,0,1,0,0,0});
    }, 1);  // Both send and receive interrupted once.
    scenario(1, [] {
        expect_query();
        // A completion for another command cannot select a controller.
        reply({1,0,255,255,7,0,1,0,0,1,0,2,0});
        reply({4,0,1,0,0,0});
    });
    scenario(-1, [] {
        expect_query();
        // Controller rejected Read Index List.
        reply({1,0,255,255,3,0,3,0,1});
        reply({4,0,1,0,0,0});
    });
    scenario(-1, [] {
        expect_query();
        // An incomplete list is not a successful controller selection.
        reply({1,0,255,255,7,0,3,0,0,2,0,1,0});
        reply({4,0,1,0,0,0});
    });
    scenario(2, [] {
        expect_query();
        // Ignore an unrelated event and a nonempty Index Added.
        reply({12,0,1,0,0,5});
        reply({4,0,1,0,1,0,0});
        reply({1,0,255,255,7,0,3,0,0,1,0,2,0});
    });
}
