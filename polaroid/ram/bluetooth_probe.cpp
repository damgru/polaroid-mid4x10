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
static bool respond(int fd) {
    uint8_t cmd[260];
    ssize_t n = read(fd, cmd, sizeof(cmd));
    if (n >= 5 && cmd[0] == 2) {
        // Loop an ACL frame back unchanged through the Linux user channel.
        CHECK(n == 5 + cmd[3] + (cmd[4] << 8));
        CHECK(write(fd, cmd, n) == n);
        return true;
    }
    CHECK(n >= 4 && cmd[0] == 1 && n == 4 + cmd[3]);
    uint8_t reply[258] = {4, 0x0e, 4, 1, cmd[1], cmd[2], 0};
    unsigned opcode = cmd[1] | cmd[2] << 8;
#ifdef VQ0_ROM
    static bool setup;
#endif
    switch (opcode) {
#ifdef VQ0_ROM
        case 0xfc61: // Read controller identification registers
            CHECK(cmd[3] == 5 && (cmd[5] == 0x38 || cmd[5] == 0xa4));
            if (cmd[5] == 0x38) {
                reply[7] = 0x23;
                reply[8] = 0x87;
                setup = true;
            }
            reply[2] += 2;
            break;
        case 0xfc6d:
            reply[7] = VQ0_ROM;
            reply[2]++;
            break;
        case 0xfc20:
            CHECK(cmd[3] && fragment(cmd));
            reply[7] = cmd[4];
            reply[2]++;
            break;
#endif
        case 0x1001:
            reply[7] = reply[10] = 1;
#ifdef VQ0_ROM
            if (setup) {
                reply[7] = reply[10] = 6;
                reply[8] = 0x0b;
                reply[11] = 0x5d;
                reply[13] = 0x23;
                reply[14] = 0x87;
                setup = false;
            }
#endif
            reply[2] += 8;
            break;
        case 0x1003: reply[2] += 8; break; // features
        case 0x1005: reply[7] = 64; reply[10] = 4; reply[2] += 7; break; // ACL buffers
        case 0x1009: reply[7] = 1; reply[12] = 2; reply[2] += 6; break; // synthetic address
        case 0x0c14: reply[2] += 248; break; // local name
        case 0x0c23: reply[2] += 3; break; // class
        case 0x0c25: reply[2] += 2; break; // voice
        case 0x0c38: reply[7] = 1; reply[2]++; break; // supported IAC count
        case 0x0c39: reply[7] = 1; reply[8] = 0x33; reply[9] = 0x8b; reply[10] = 0x9e; reply[2] += 4; break;
        case 0x0c03: case 0x0c05: case 0x0c16: case 0x0c18: case 0x0c1a: case 0x0c2f: break;
        default: dprintf(1, "Unexpected VHCI command %04x\n", opcode); return false;
    }
    CHECK(write(fd, reply, 3 + reply[2]) == 3 + reply[2]);
    return true;
}

static bool blocked(bool expected) {
    // One virtual controller, no physical Wi-Fi or other rfkill devices.
    FILE* state = fopen("/sys/class/rfkill/rfkill0/soft", "r");
    CHECK(state);
    int value = fgetc(state);
    fclose(state);
    CHECK(value == (expected ? '1' : '0'));
    return true;
}

static bool exchange() {
    NetBluetoothMgmt transport;
    int fd = transport.openHci();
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

extern "C" int bluetooth_ready() {
    int module = open("/hci_vhci.ko", O_RDONLY);
    CHECK(module >= 0 && syscall(__NR_finit_module, module, "", 0) == 0);
    close(module);
    CHECK(node("vhci") && node("rfkill"));
    CHECK(chown("/dev/rfkill", 1002, 1002) == 0);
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
    pid_t hal = fork();
    CHECK(hal >= 0);
    if (!hal) {
        close(fd);
        alarm(10);
        _exit(client() ? 0 : 13);
    }
    int status;
    bool ok = waitpid(hal, &status, 0) == hal && WIFEXITED(status) && WEXITSTATUS(status) == 0;
    CHECK(kill(peer, SIGTERM) == 0 && waitpid(peer, &status, 0) == peer);
    close(fd);
    CHECK(ok && WIFSIGNALED(status) && WTERMSIG(status) == SIGTERM);
    dprintf(1, "MIDB147PCE51: Android HCI user channel H4 reset and ACL verified twice\n");
    return true;
}
