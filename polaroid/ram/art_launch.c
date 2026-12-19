// QEMU-only launcher for a standalone ART process in a disposable initramfs.
#include <errno.h>
#include <linux/membarrier.h>
#include <stdio.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#define ART "/apex/com.android.art"
#define J ART "/javalib/"

static void launch(void)
{
#ifdef ZYGOTE_TEST
    // Match system/core/rootdir/init.rc before the child changes UID.
    const struct rlimit nice = {40, 40};
    if (setrlimit(RLIMIT_NICE, &nice))
        _exit(7);
#endif
    char *args[] = {
        ART "/bin/dalvikvm32", "-Xms8m", "-Xmx64m", "-Xusejit:true", "-verbose:jit",
        "-Xjitthreshold:1000", "-Xjitwarmupthreshold:500", "-Ximage:/nonexistent/boot.art",
#ifdef ZYGOTE_TEST
        "-Xzygote", "-cp", "/probe.jar", "ZygoteProbe", NULL
#else
        "-cp", "/probe.jar", "ArtProbe", NULL
#endif
    };
    char *env[] = {
        "ANDROID_LOG_TAGS=*:v", "ANDROID_ROOT=/system", "ANDROID_ART_ROOT=" ART,
        "ANDROID_I18N_ROOT=/apex/com.android.i18n",
        "ANDROID_RUNTIME_ROOT=/apex/com.android.runtime",
        "ANDROID_TZDATA_ROOT=/apex/com.android.tzdata",
        "ANDROID_DATA=/data", "TMPDIR=/data/local/tmp",
        "BOOTCLASSPATH=" J "core-oj.jar:" J "core-libart.jar:" J "okhttp.jar:"
        J "bouncycastle.jar:" J "apache-xml.jar:/apex/com.android.i18n/javalib/core-icu4j.jar",
        NULL
    };
    execve(args[0], args, env);
    _exit(14);
}

void _start(void)
{
    if (syscall(SYS_membarrier, MEMBARRIER_CMD_REGISTER_PRIVATE_EXPEDITED, 0, 0) ||
        syscall(SYS_membarrier, MEMBARRIER_CMD_PRIVATE_EXPEDITED, 0, 0)) {
        dprintf(1, "ART barrier failed: %m\n");
        _exit(2);
    }
    int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = "/dev/socket/logdw"};
    if (bind(fd, (void *)&addr, sizeof(addr)))
        _exit(3);
    pid_t child = fork();
    if (child < 0)
        _exit(4);
    if (!child)
        launch();

    // Forward liblog messages to the VM console without requiring Android logd.
    int status;
    for (;;) {
        char buf[8192];
        int n = recv(fd, buf, sizeof(buf), MSG_DONTWAIT);
        if (n < 0 && errno != EAGAIN && errno != EINTR)
            _exit(5);
        if (n < 13) {
            pid_t done = waitpid(child, &status, WNOHANG);
            if (done == child)
                break;
            if (done < 0 && errno != EINTR)
                _exit(6);
            usleep(1000);
            continue;
        }
        // Skip the packed Android log header (11 bytes) and priority byte.
        for (int i = 12; i < n; i++)
            if (!buf[i])
                buf[i] = ' ';
        buf[n - 1] = '\n';
        write(1, buf + 12, n - 12);
    }
    dprintf(1, "VM exit %d\n", status);
    _exit(status ? 1 : 0);
}
