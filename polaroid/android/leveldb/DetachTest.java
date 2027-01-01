import java.io.File;
import java.io.IOException;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

// The runner inserts the Android methods here. Only the daemon and platform are fake.
final class DetachTest {
    private static final String VOLUME_EXTERNAL_PRIMARY = "external_primary";
    private static final String PUBLIC = "1234-5678";
    private static final String TAG = "test";
    private static String LOWER_FS_RECOVERY_DIRECTORY_PATH;
    private static final int MEDIA_PROVIDER_VOLUME_RECOVERY_REPORTED__VOLUME__EXTERNAL_PRIMARY = 1;
    private static final int MEDIA_PROVIDER_VOLUME_RECOVERY_REPORTED__VOLUME__PUBLIC = 2;

    static class MediaStore {
        static final String VOLUME_INTERNAL = "internal";
    }

    static class DatabaseBackupAndRecovery {
        static final String EXTERNAL_PRIMARY_ROOT_PATH = "unused";
    }

    static class SystemClock {
        static long elapsedRealtime() { return System.nanoTime() / 1_000_000; }
    }

    static class Log {
        static void v(String tag, String message) {}
        static void d(String tag, String message) {}
        static void i(String tag, String message) {}
        static void w(String tag, String message) {}
        static void e(String tag, String message, Exception e) {
            if (!(e instanceof IOException)) throw new AssertionError(e);
        }
    }

    static class MediaProviderStatsLog {
        static final int BACKUP_SETUP_STATUS_REPORTED = 0;
        static final int BACKUP_SETUP_STATUS_REPORTED__STATUS__ATTEMPTED = 1;
        static final int BACKUP_SETUP_STATUS_REPORTED__STATUS__SUCCESS = 2;
        static final int BACKUP_SETUP_STATUS_REPORTED__STATUS__FAILURE = 3;
        static void write(int atom, int status, int volume) {}
    }

    private final CountDownLatch opening = new CountDownLatch(1);
    private final CountDownLatch release = new CountDownLatch(1);
    private final FuseDaemon daemon = new FuseDaemon();
    private int calls;
    private boolean fail;

    final class FuseDaemon {
        void setupVolumeDbBackup() throws Exception { open(VOLUME_EXTERNAL_PRIMARY); }
        void setupPublicVolumeDbBackup(String volume) throws Exception {
            check(PUBLIC.equals(volume), "wrong public volume");
            open(volume);
        }

        private void open(String volume) throws Exception {
            calls++;
            opening.countDown();
            check(release.await(10, TimeUnit.SECONDS), "daemon release timeout");
            if (fail) throw new IOException(volume);
        }
    }

    boolean isStableUrisEnabled(String name) { return true; }
    String getFuseFilePathFromVolumeName(String name) { return name; }
    FuseDaemon getFuseDaemonForFileWithWait(File file) { return daemon; }
    FuseDaemon getFuseDaemonForPath(String path) { return daemon; }

    // METHODS

    static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    private void run(String volume, String removed, boolean stock) throws Exception {
        FutureTask<Void> setup = new FutureTask<>(() -> setupVolumeDbBackupAndRecovery(volume), null);
        Thread.ofPlatform().daemon().start(setup);
        try {
            check(opening.await(5, TimeUnit.SECONDS), "setup did not reach daemon");
            FutureTask<Void> detach = new FutureTask<>(() -> onDetachVolume(removed), null);
            Thread.ofPlatform().daemon().start(detach);
            detach.get(5, TimeUnit.SECONDS);
        } finally {
            release.countDown();
        }
        setup.get(5, TimeUnit.SECONDS);
        boolean cached = stock || !volume.equals(removed);
        check(mSetupCompleteVolumes.contains(volume) == cached, "unexpected cache after detach");
        setupVolumeDbBackupAndRecovery(volume);
        check(calls == (cached ? 1 : 2) && mSetupCompleteVolumes.contains(volume), "bad retry");
        onDetachVolume(volume);
        check(!mSetupCompleteVolumes.contains(volume), "detach did not clear cache");
        fail = true;
        int previous = calls;
        setupVolumeDbBackupAndRecovery(volume);
        check(calls == previous + 1 && !mSetupCompleteVolumes.contains(volume), "failed open cached");
        fail = false;
        setupVolumeDbBackupAndRecovery(volume);
        check(calls == previous + 2 && mSetupCompleteVolumes.contains(volume), "retry after error");
    }

    public static void main(String[] args) throws Exception {
        boolean stock = "stock".equals(args[0]);
        check(stock || "fixed".equals(args[0]), "expected stock or fixed");
        LOWER_FS_RECOVERY_DIRECTORY_PATH = args[1];
        for (String volume : new String[]{VOLUME_EXTERNAL_PRIMARY, PUBLIC}) {
            new DetachTest().run(volume, volume, stock);
            new DetachTest().run(volume, "9999-0000", stock);
        }
        System.out.println(stock ? "PASS reproduced stale setup cache after detach"
                                 : "PASS detach during setup, unrelated detach and recovery retry");
    }
}
