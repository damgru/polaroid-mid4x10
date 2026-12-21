// QEMU only. Run Android's Linux Bluetooth transport against a minimal VHCI peer.
#include <cerrno>
#include <cstdint>
#include <linux/capability.h>
#include <sys/prctl.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <unistd.h>
#include <time.h>
#include "h4_protocol.h"
#include "net_bluetooth_mgmt.h"

using aidl::android::hardware::bluetooth::impl::NetBluetoothMgmt;
using android::hardware::bluetooth::hci::H4Protocol;
using android::hardware::bluetooth::hci::PacketType;

#define CHECK(test) do { if (!(test)) { \
    dprintf(1, "VHCI failure line %d errno %d: %s\n", __LINE__, errno, #test); return false; \
} } while (0)

static bool node(const char* name) {
    char path[80];
    snprintf(path, sizeof(path), "/sys/class/misc/%s/dev", name);
    FILE* file = fopen(path, "r");
    unsigned major_no, minor_no;
    CHECK(file && fscanf(file, "%u:%u", &major_no, &minor_no) == 2);
    fclose(file);
    snprintf(path, sizeof(path), "/dev/%s", name);
    CHECK(mknod(path, S_IFCHR | 0600, makedev(major_no, minor_no)) == 0);
    return true;
}

#ifdef VQ0_ROM
// Compare each HCI download fragment to an independently selected EPATCH.
// Only the synthetic controller reads the expected bytes.
static bool fragment(const uint8_t* cmd) {
    static FILE* expected;
    static unsigned index;
    if (!expected) {
        expected = fopen("/expected.bin", "rb");
        CHECK(expected);
        index = 0;
    }
    uint8_t block[252];
    size_t size = fread(block, 1, sizeof(block), expected);
    bool last = size < sizeof(block);
    CHECK(!ferror(expected) && cmd[3] == size + 1);
    CHECK(cmd[4] == (index | (last ? 0x80 : 0)) && !memcmp(block, cmd + 5, size));
    ++index;
    if (last) {
        fclose(expected);
        expected = nullptr;
        dprintf(1, "MIDB147PCE51: VQ0 ROM %d firmware stream matched (%u fragments)\n", VQ0_ROM, index);
    }
    return true;
}
#endif

// Only the commands needed to initialise a simple BR/EDR controller.
#include "vhci_peer.h"

static bool blocked(bool expected) {
    // One virtual controller, no physical Wi-Fi or other rfkill devices.
    FILE* state = fopen("/sys/class/rfkill/rfkill0/soft", "r");
    CHECK(state);
    int value = fgetc(state);
    fclose(state);
    CHECK(value == (expected ? '1' : '0'));
    return true;
}

#ifdef DELAY_VHCI
static int64_t millis(clockid_t id) {
    timespec t;
    if (clock_gettime(id, &t)) _exit(14);
    return int64_t(t.tv_sec) * 1000 + t.tv_nsec / 1000000;
}
#endif

static bool exchange() {
    NetBluetoothMgmt transport;
#ifdef DELAY_VHCI
    static bool first = true;
    auto start = millis(CLOCK_MONOTONIC);
    auto cpu = millis(CLOCK_THREAD_CPUTIME_ID);
#endif
    int fd = transport.openHci();
#ifdef DELAY_VHCI
    if (first) {
        dprintf(1, "VHCI delayed attach wall=%lld cpu=%lld ms\n",
                millis(CLOCK_MONOTONIC) - start, millis(CLOCK_THREAD_CPUTIME_ID) - cpu);
        first = false;
    }
#endif
    CHECK(fd >= 0 && blocked(false));
    bool received = false;
    auto unexpected = [](const auto&) { _exit(10); };
    const std::vector<uint8_t> acl = {1, 0x20, 8, 0, 4, 0, 0x40, 0, 0, 0x55, 0xaa, 0xff};
    bool echoed = false;
    H4Protocol h4(fd, unexpected,
        [&](const std::vector<uint8_t>& packet) { echoed = packet == acl; }, unexpected,
        [&](const std::vector<uint8_t>& event) {
            received = event == std::vector<uint8_t>{0x0e, 4, 1, 3, 0x0c, 0};
        }, unexpected, [] { _exit(11); });
    // Android 17 returns zero even on a complete writev. Verify the event below.
    h4.Send(PacketType::COMMAND, {3, 0x0c, 0});
    pollfd wait = {fd, POLLIN, 0};
    CHECK(poll(&wait, 1, 2000) == 1 && (wait.revents & POLLIN));
    h4.OnDataReady();
    CHECK(received);
    h4.Send(PacketType::ACL_DATA, acl);
    CHECK(poll(&wait, 1, 2000) == 1 && (wait.revents & POLLIN));
    h4.OnDataReady();
    CHECK(echoed);
    transport.closeHci();
    return blocked(true);
}

static bool client() {
    // Run as AID_BLUETOOTH with only the service's network capability.
    CHECK(prctl(PR_SET_KEEPCAPS, 1L, 0L, 0L, 0L) == 0);
    CHECK(setgid(1002) == 0 && setuid(1002) == 0);
    __user_cap_header_struct header = {_LINUX_CAPABILITY_VERSION_3, 0};
    __user_cap_data_struct caps[2] = {};
    caps[0].permitted = caps[0].effective = 1U << CAP_NET_ADMIN;
    CHECK(syscall(__NR_capset, &header, caps) == 0);
    return exchange() && exchange();
}

static pid_t start_client(int fd) {
    pid_t hal = fork();
    if (!hal) {
        if (fd >= 0) close(fd);
        alarm(10);
        _exit(client() ? 0 : 13);
    }
    return hal;
}

extern "C" int bluetooth_ready() {
    int module = open("/hci_vhci.ko", O_RDONLY);
    CHECK(module >= 0 && syscall(__NR_finit_module, module, "", 0) == 0);
    close(module);
    CHECK(node("vhci") && node("rfkill"));
    CHECK(chown("/dev/rfkill", 1002, 1002) == 0);
#ifdef DELAY_VHCI
    pid_t hal = start_client(-1);
    CHECK(hal >= 0);
    CHECK(sleep(2) == 0);
#endif
    int fd = open("/dev/vhci", O_RDWR);
    const uint8_t create[] = {0xff, 0};
    uint8_t index[4];
    CHECK(fd >= 0 && write(fd, create, 2) == 2 && read(fd, index, 4) == 4);
    CHECK(index[0] == 0xff && !index[1] && !index[2] && !index[3]);
    pid_t peer = fork();
    CHECK(peer >= 0);
    if (!peer) {
        while (respond(fd)) {}
        _exit(12);
    }
#ifndef DELAY_VHCI
    pid_t hal = start_client(fd);
    CHECK(hal >= 0);
#endif
    int status;
    bool ok = waitpid(hal, &status, 0) == hal && WIFEXITED(status) && WEXITSTATUS(status) == 0;
    CHECK(kill(peer, SIGTERM) == 0 && waitpid(peer, &status, 0) == peer);
    close(fd);
    CHECK(ok && WIFSIGNALED(status) && WTERMSIG(status) == SIGTERM);
    dprintf(1, "MIDB147PCE51: Android HCI user channel H4 reset and ACL verified twice\n");
    return true;
}
