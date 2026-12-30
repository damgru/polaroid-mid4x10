import android.app.usage.ExternalStorageStats;
import android.app.usage.IStorageStatsManager;
import android.os.Build;
import android.os.Process;
import android.os.ServiceManager;
import android.os.SystemProperties;

/** Query Android 17 as the user 0 shell in a disposable SD guest. */
public final class MediaQuota {
    public static void main(String[] args) throws Exception {
        if (Process.myUid() != 2000 || Build.VERSION.SDK_INT != 37
                || SystemProperties.getBoolean("fw.disable_quota", false)) {
            throw new IllegalStateException("Expected API 37 shell with quotas enabled");
        }
        IStorageStatsManager manager = IStorageStatsManager.Stub.asInterface(
                ServiceManager.getServiceOrThrow("storagestats"));
        String caller = "com.android.shell";
        if (!manager.isQuotaSupported(null, caller)) {
            throw new IllegalStateException("No internal volume quota support");
        }
        ExternalStorageStats stats = manager.queryExternalStatsForUser(null, 0, caller);
        System.out.println("MID4X10-media-bytes " + stats.getTotalBytes() + " "
                + stats.getAudioBytes() + " " + stats.getVideoBytes() + " " + stats.getImageBytes());
    }
}
