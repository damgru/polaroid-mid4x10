// QEMU-only JNI glue between the real Android 17 ART fork hooks.
#include <errno.h>
#include <grp.h>
#include <jni.h>
#include <sched.h>
#include <seccomp_policy.h>
#include <stdio.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) { dprintf(1, "Fork check %d failed: %m\n", __LINE__); _exit(1); } } while (0)

extern "C" JNIEXPORT jint JNICALL Java_ZygoteProbe_forkChild(JNIEnv *, jclass, jint uid)
{
    CHECK(uid == 1000 || uid == 10001 || uid == 10002);
    pid_t pid = fork();
    if (pid != 0)
        return pid;

    CHECK(!unshare(CLONE_NEWNS));
    CHECK(!mount(nullptr, "/", nullptr, MS_PRIVATE | MS_REC, nullptr));
    CHECK(!mount("tmpfs", "/data/local/tmp", "tmpfs", MS_NODEV | MS_NOSUID | MS_NOEXEC,
                 "size=2M,mode=0700"));
    CHECK(!chown("/data/local/tmp", uid, uid));
    CHECK(!setgroups(0, nullptr));
    CHECK(!setresgid(uid, uid, uid));
    CHECK(!prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0));
    CHECK(uid == 1000 ? set_system_seccomp_filter() : set_app_seccomp_filter());
    CHECK(!setresuid(uid, uid, uid));
    CHECK(prctl(PR_GET_SECCOMP, 0, 0, 0, 0) == 2);
    CHECK(!getgroups(0, nullptr));
    CHECK(geteuid() == (uid_t)uid && getegid() == (gid_t)uid);
    dprintf(1, "ART filter %s pid %d\n", uid == 1000 ? "system" : "app", getpid());
    return 0;
}

extern "C" JNIEXPORT jint JNICALL Java_ZygoteProbe_waitChild(JNIEnv *, jclass, jint pid)
{
    int status;
    pid_t result;
    do {
        result = waitpid(pid, &status, 0);
    } while (result < 0 && errno == EINTR);
    return result == pid ? status : -1;
}
