// Freestanding ARM EABI PID 1. Diskless by default.
#include "arm_io.h"
#ifdef SD_WAIT_PANEL
#include "wait_panel.h"
#endif

static int first_line(const char *file)
{
    char line[128];
    long fd = syscall5(5, (word)file, 0, 0, 0, 0);
    if (fd < 0)
        return 0;
    long n = syscall5(3, fd, (word)line, sizeof(line) - 1, 0, 0);
    syscall5(6, fd, 0, 0, 0, 0);
    if (n <= 0)
        return 0;
    line[n] = 0;
    for (long i = 0; i < n; i++)
        if (line[i] == '\n')
            line[i] = 0;
    say(line);
    say("\n");
    return 1;
}

#if defined(PMIC_BUS_TEST) || defined(SD_WAIT_SNAPSHOT)
static int load_module(const char *file, const char *args)
{
    long fd = syscall5(5, (word)file, 0, 0, 0, 0);
    if (fd < 0)
        return 0;
    long ret = syscall5(379, fd, (word)args, 0, 0, 0);
    syscall5(6, fd, 0, 0, 0, 0);
    return ret == 0;
}

#ifdef IRQ_SNAPSHOT
#define SNAPSHOT_ARGS "irq_pins=1"
#elif defined(CAMERA_SNAPSHOT)
#define SNAPSHOT_ARGS "camera=1"
#else
#define SNAPSHOT_ARGS ""
#endif

#ifdef IOMUX_SNAPSHOT
#define SAMPLE_PATH "/sys/module/mid4x10_iomux/parameters/snapshot"
#define MISSING_SAMPLE "MIDB147PCE51: IOMUX unavailable\n"
#else
#define SAMPLE_PATH "/sys/bus/i2c/devices/0-0034/snapshot"
#define MISSING_SAMPLE "MIDB147PCE51: AXP192 unavailable\n"
#endif

// Read the driver's cached sample. Never poll the physical bus from PID 1.
static const char *snapshot_report(void)
{
    static char line[64];
    long fd = syscall5(5, (word)SAMPLE_PATH, 0, 0, 0, 0);
    if (fd >= 0) {
        long n = syscall5(3, fd, (word)line, sizeof(line) - 1, 0, 0);
        syscall5(6, fd, 0, 0, 0, 0);
        if (n > 0 && line[n - 1] == '\n') {
            line[n] = 0;
            return line;
        }
    }
    return MISSING_SAMPLE;
}
#endif

#ifdef RECOVERY_DIAGNOSTIC
// Disposable VM only. Report through the inherited console. The optional
// SD probe mounts devtmpfs and opens one block device read-only; it never
// mounts a partition or starts Android services.
#ifdef RECOVERY_SD_DIAGNOSTIC
static int verify_sd_sector(void)
{
    static const char device[] = "/dev/mmcblk0";
    static const unsigned char expected[] = "MID4X10-SD-PID1-SECTOR-READ-V1";
    static const long interval[] = {0, 10000000};
    unsigned char sector[512];

    // mmcblk0 is internal eMMC on the physical tablet. Fail closed
    // before opening a block device unless sysfs reports exactly SD.
    if (syscall5(21, (word)"sysfs", (word)"/sys", (word)"sysfs", 15, 0) < 0)
        return 0;
    long type = syscall5(5, (word)"/sys/block/mmcblk0/device/type", 0, 0, 0, 0);
    if (type < 0)
        return 0;
    unsigned char media[8];
    long n = syscall5(3, type, (word)media, sizeof(media), 0, 0);
    syscall5(6, type, 0, 0, 0, 0);
    if (n != 3 || media[0] != 'S' || media[1] != 'D' || media[2] != '\n')
        return 0;
    if (syscall5(21, (word)"devtmpfs", (word)"/dev", (word)"devtmpfs", 0, 0) < 0)
        return 0;
    for (int attempt = 0; attempt < 200; attempt++) {
        long fd = syscall5(5, (word)device, 0, 0, 0, 0);
        if (fd >= 0) {
            long offset = syscall5(19, fd, 0x2340UL * 512, 0, 0, 0);
            long count = offset == 0x2340UL * 512 ?
                         syscall5(3, fd, (word)sector, sizeof(sector), 0, 0) : -1;
            syscall5(6, fd, 0, 0, 0, 0);
            int match = count == sizeof(sector);
            for (word i = 0; match && i < sizeof(sector); i++)
                match = sector[i] == (i < sizeof(expected) - 1 ? expected[i] : 0xa5);
            return match;
        }
        syscall5(162, (word)interval, 0, 0, 0, 0);
    }
    return 0;
}
#endif

void _start(void)
{
    if (syscall5(20, 0, 0, 0, 0, 0) != 1)
        syscall5(1, 1, 0, 0, 0, 0);
    say("MID4X10: recovery diagnostic entered\n");
    int ready = syscall5(21, (word)"proc", (word)"/proc", (word)"proc", 15, 0) == 0 &&
                first_line("/proc/sys/kernel/osrelease") && first_line("/proc/meminfo");
#ifdef RECOVERY_SD_DIAGNOSTIC
    int sd = ready && verify_sd_sector();
    say(sd ? "MID4X10: SD sector verified\n" : "MID4X10: SD sector read failed\n");
    ready = ready && sd;
#endif
    say(ready ? "MID4X10: recovery diagnostic waiting\n" : "MID4X10: diagnostic failed\n");
    for (;;)
        syscall5(29, 0, 0, 0, 0, 0);
}
#elif defined(PMIC_BUS_TEST)
// Only in the diskless test archive. No physical I2C controller.
void _start(void)
{
    const char *voltage = "/sys/class/power_supply/battery/voltage_now";
    if (syscall5(20, 0, 0, 0, 0, 0) != 1)
        syscall5(1, 1, 0, 0, 0, 0);
    if (syscall5(21, (word)"sysfs", (word)"/sys", (word)"sysfs", 14, 0) != 0 ||
        !load_module("/mid4x10_bus_test.ko", ""))
        goto wait;
    if (load_module("/mid4x10_snapshot.ko", SNAPSHOT_ARGS)) {
        say(snapshot_report());
        say(snapshot_report());
        say("MID4X10 snapshot poweroff\n");
        syscall5(88, 0xfee1dead, 672274793, 0x4321fedc, 0, 0);
        goto wait;
    }
    if (load_module("/mid4x10_power.ko", "") &&
        load_module("/mid4x10_gpio.ko", "") &&
#ifdef PMIC_CAMERA_TEST
        load_module("/mid4x10_camera_gpio.ko", "") &&
#endif
        first_line(voltage) && first_line("/sys/class/power_supply/battery/current_now")) {
        long control = syscall5(5, (word)"/sys/module/mid4x10_bus_test/parameters/adc", 1, 0, 0, 0);
        if (control >= 0 && syscall5(4, control, (word)"0", 1, 0, 0) == 1) {
            char buf[32];
            long fd = syscall5(5, (word)voltage, 0, 0, 0, 0);
            if (fd >= 0 && syscall5(3, fd, (word)buf, sizeof(buf), 0, 0) == -61)
                say("MID4X10 PMIC ADC disabled ENODATA\n");
            else
                say("MID4X10 PMIC unexpected ADC result\n");
        }
        say("MID4X10 PMIC poweroff\n");
        syscall5(88, 0xfee1dead, 672274793, 0x4321fedc, 0, 0);
    }
wait:
    for (;;)
        syscall5(29, 0, 0, 0, 0, 0);
}
#else
// Android 17 rootdir/init.rc mounts binderfs with stats=global and
// expects these three device nodes. BINDER_VERSION is _IOWR('b', 9, int).
static int protocol8(const char *node)
{
    long fd = syscall5(5, (word)node, 2, 0, 0, 0);
    if (fd < 0)
        return 0;
    int version = 0;
    long ret = syscall5(54, fd, 0xc0046209, (word)&version, 0, 0);
    syscall5(6, fd, 0, 0, 0, 0);
    return ret == 0 && version == 8;
}

static int binder_ready(void)
{
    const char *path = "/dev/binderfs";
    return syscall5(39, (word)path, 0755, 0, 0, 0) == 0 &&
           syscall5(21, (word)"binder", (word)path, (word)"binder",
                    0, (word)"stats=global") == 0 &&
           protocol8("/dev/binderfs/binder") &&
           protocol8("/dev/binderfs/hwbinder") &&
           protocol8("/dev/binderfs/vndbinder");
}

#ifdef FIRST_STAGE_TEST
#include "first_stage.h"
#endif

#ifdef STOCK_DISK_TEST
#include "stock_mount.h"
#endif

void _start(void)
{
    if (syscall5(20, 0, 0, 0, 0, 0) != 1)
        syscall5(1, 1, 0, 0, 0, 0); // refuse to run outside PID 1

#ifdef FIRST_STAGE_TEST
    int devices = first_stage_mounts();
    say(devices ? "MIDB147PCE51: early mounts ready\n" : "MIDB147PCE51: early mounts failed\n");
    say("MIDB147PCE51: ARM init entered\n");
    int ready = devices && first_line("/proc/sys/kernel/osrelease") && first_line("/proc/meminfo");
#else
    say("MIDB147PCE51: ARM init entered\n");
    int ready = syscall5(21, (word)"proc", (word)"/proc", (word)"proc", 14, 0) == 0 &&
                first_line("/proc/sys/kernel/osrelease") && first_line("/proc/meminfo");

    int devices = syscall5(21, (word)"devtmpfs", (word)"/dev",
                           (word)"devtmpfs", 10, 0) == 0;
#endif
    say(ready ? "MIDB147PCE51: PID1 ready\n" : "MIDB147PCE51: probe failed\n");
    int binder = binder_ready();
    say(binder ? "MIDB147PCE51: binderfs protocol 8 x3 ready\n" :
                 "MIDB147PCE51: binderfs unavailable or incompatible\n");

#ifdef ANDROID_TEST
    if (!devices)
        say("MIDB147PCE51: device setup failed\n");
    long child = syscall5(2, 0, 0, 0, 0, 0); // fork
    if (child == 0) {
#ifdef STOCK_DISK_TEST
        if (!stock_mount())
            syscall5(1, 126, 0, 0, 0, 0);
        say("Stock system mounted read-only at sector 614400\n");
        const char *args[] = {"/stock-test", 0};
#else
        const char *args[] = {"/system/bin/probe", 0};
#endif
        const char *env[] = {0};
        syscall5(11, (word)args[0], (word)args, (word)env, 0, 0);
        syscall5(1, 127, 0, 0, 0, 0);
    }
    int status = -1;
    if (child > 0 && syscall5(114, child, (word)&status, 0, 0, 0) == child && !status)
        say("MIDB147PCE51: Android child exited cleanly\n");
    else
        say("MIDB147PCE51: Android child failed\n");
#else
    // Give the host time to enumerate CDC ACM. Never wait for its input.
    // Keep the descriptor open to avoid blocking on the gadget close drain.
    long usb = -1;
    static const long long interval[] = {1, 0};
#ifdef SD_WAIT
    // A restart with the same removable medium can select this probe again.
#ifdef SD_WAIT_SNAPSHOT
    const char *ok = MISSING_SAMPLE;
    if (ready && devices && binder &&
        syscall5(21, (word)"sysfs", (word)"/sys", (word)"sysfs", 15, 0) == 0) {
        if (load_module("/mid4x10_snapshot.ko", SNAPSHOT_ARGS)) {
            say("MIDB147PCE51: snapshot module loaded\n");
            ok = snapshot_report();
        }
        syscall5(52, (word)"/sys", 0, 0, 0, 0);
    }
    say(ok);
#else
    const char *ok = "MIDB147PCE51: PID1 and Binder 8 x3 OK SD WAIT\n";
#endif
#ifdef SD_WAIT_PANEL
    int panel_attempts = 5;
#endif
    say("MIDB147PCE51: diskless SD wait entered\n");
    for (;;) {
#else
    const char *ok = "MIDB147PCE51: PID1 and Binder 8 x3 OK\n";
    for (int i = 0; i < 20; i++) {
#endif
        if (devices && usb < 0)
            usb = syscall5(5, (word)"/dev/ttyGS0", 1 | 0400 | 04000, 0, 0, 0);
        if (usb >= 0) {
            const char *report = ready && binder ? ok : "MIDB147PCE51: probe failed\n";
#ifdef SD_WAIT
            // tty_hangup leaves the old gadget descriptor returning EIO.
            // Keep it open on transient backpressure to avoid close drain.
            if (emit(usb, report) == -5) {
                syscall5(6, usb, 0, 0, 0, 0);
                usb = -1;
            }
#else
            emit(usb, report);
#endif
        }
#ifdef SD_WAIT_PANEL
        if (devices && panel_attempts > 0) {
            panel_attempts--;
            if (show_wait_panel(ready && binder)) {
                say("MIDB147PCE51: panel readback OK\n");
                panel_attempts = 0;
            } else if (!panel_attempts) {
                say("MIDB147PCE51: panel unavailable\n");
            }
        }
#endif
        if (syscall5(407, 1, 0, (word)interval, 0, 0) < 0)
            break;
    }
#endif
#ifndef SD_WAIT
    say("MIDB147PCE51: requesting reboot\n");
    syscall5(88, 0xfee1dead, 672274793, 0x01234567, 0, 0);
    say("MIDB147PCE51: reboot failed\n");
#endif
    for (;;)
        syscall5(29, 0, 0, 0, 0, 0);
}
#endif
