// Link into both AP and DHCP executables. No configuration is done before the checks.
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static bool exact(const char *path, const char *expected, size_t size) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return false;
    char data[64];
    ssize_t n = read(fd, data, sizeof(data));
    close(fd);
    return n == (ssize_t)size && memcmp(data, expected, size) == 0;
}

static bool two_radios(void) {
    DIR *dir = opendir("/sys/class/ieee80211");
    if (!dir) return false;
    unsigned count = 0;
    errno = 0;
    for (struct dirent *entry; (entry = readdir(dir));)
        if (entry->d_name[0] != '.') count++;
    bool complete = errno == 0;
    closedir(dir);
    struct stat s;
    return complete && count == 2 && stat("/sys/devices/virtual/mac80211_hwsim/hwsim0/net/wlan0", &s) == 0 &&
           S_ISDIR(s.st_mode) &&
           stat("/sys/devices/virtual/mac80211_hwsim/hwsim1/net/wlan1", &s) == 0 &&
           S_ISDIR(s.st_mode);
}

__attribute__((constructor)) static void require_vm(void) {
    const char marker[] = "mid4x10-disposable-hwsim-v1\n";
    const char model[] = "linux,dummy-virt";
    if (!exact("/vendor/etc/wifi/mid4x10-vm-hwsim", marker, sizeof(marker) - 1)) _exit(70);
    if (!exact("/sys/firmware/devicetree/base/model", model, sizeof(model))) _exit(71);
    if (!two_radios()) _exit(72);
}
