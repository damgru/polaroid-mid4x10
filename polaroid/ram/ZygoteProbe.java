import android.system.Os;
import dalvik.system.ZygoteHooks;
import java.io.File;

/** QEMU-only ART lifecycle test. No framework or package manager is running. */
public final class ZygoteProbe {
    private static native int forkChild(int uid);
    private static native int waitChild(int pid);
    private static int generation;

    private static int accumulate(int value, int i) {
        return value + (i & 255);
    }

    private static void warmUp() {
        int value = 0;
        for (int i = 0; i < 1048576; i++) {
            value = accumulate(value, i);
        }
        if (value != 133693440) {
            throw new AssertionError("Unexpected loop result");
        }
    }

    public static void main(String[] args) throws Exception {
        System.load("/system/lib/libzygote_probe.so");
        ZygoteHooks.onBeginPreload();
        ZygoteHooks.onEndPreload();
        ZygoteHooks.gcAndFinalize();
        int parent = Os.getpid();
        System.out.println("ART parent " + parent + " preload complete");
        for (int uid : new int[] {1000, 10001, 10002}) {
            boolean system = uid == 1000;
            ZygoteHooks.preFork();
            int pid = forkChild(uid);
            if (pid == 0) {
                if (system) {
                    ZygoteHooks.postForkSystemServer(0);
                }
                ZygoteHooks.postForkChild(0, system, false, "arm");
            }
            ZygoteHooks.postForkCommon();
            if (pid == 0) {
                if (ZygoteHooks.inZygote() || Os.getuid() != uid || Os.getgid() != uid ||
                        Os.getppid() != parent || generation != 0) {
                    throw new AssertionError("Unexpected child state");
                }
                generation = uid;
                System.out.println("ART child " + Os.getpid() + " uid " + uid + " started");
                warmUp();
                ArtProbe.main(args);
                System.out.println("ART child " + Os.getpid() + " finished");
                return;
            }
            if (pid < 0 || waitChild(pid) != 0 || !ZygoteHooks.inZygote() ||
                    Os.getuid() != 0 || generation != 0 ||
                    new File("/data/local/tmp/art-test.bin").exists()) {
                throw new AssertionError("Child failed or parent state changed");
            }
            System.out.println("ART parent " + parent + " reaped " + pid);
        }
    }
}
