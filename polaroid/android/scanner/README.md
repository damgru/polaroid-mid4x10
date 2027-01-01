# Defer scanner DRM discovery on Android 17

MediaProvider constructs ModernMediaScanner before ExternalStorageService
can start a volume session. The scanner normally starts two DRM handler
threads and queries device MIME types at construction. This optional patch
delays both operations until the first non-directory file visit.
Directories have no MIME type and skip discovery even when their names
look like protected files. Directory traversal after a failed discovery
also leaves the retry for the next file.
It can coexist with the picker and recovery database experiments.

Run the host check from the repository root against an unmodified AOSP
checkout with the Linux JDK 21 prebuilt. Apply only to a disposable copy.

```sh
python3 -B polaroid/android/scanner/check_scanner.py "$AOSP"
git -C "$PRIVATE_AOSP/packages/providers/MediaProvider" apply \
    "$PWD/polaroid/android/scanner/defer-drm.patch"
# In the disposable tree's configured shell
m com.android.mediaprovider systemimage
```

A private lock serializes discovery per scanner. The volatile reference
publishes the client and MIME set together. Discovery runs with provider
identity, and the original identity is restored before MIME resolution.
A failed discovery closes the new client and propagates the failure. The
next visit retries. Ordinary files still pass through the device MIME
check. Protected files still use the DRM client to resolve their type.

The host check compiles the patched constructor, discovery and MIME
dispatch with fake Android services. It covers failure, retry, a directory,
an unresolved protected file and 100 races of eight simultaneous visits.
The complete patched scanner also compiled against the Android 17 build
jars. Neither check measures startup cost or exercises device DRM plugins.

Compare cold volume session times and first scan times in a guest before
adopting the patch. A scan can still precede service binding. Deferral
moves the first lookup cost and changes when discovery errors surface.
Rebuild without the patch to restore eager discovery.

The earlier ARMv7 experiment, before excluding directories, includes the directory ownership, picker,
parallel recovery and error reporting changes. The scanner class and
its nested DrmSupport compiled into the module jar. Both APK and APEX
passed v3 signature verification. The staged system with matching ODEX
and VDEX passed the ext4 check and byte comparison in the virtual card.

On that earlier run two mounts timed out before provider attachment.
From the first request, attachment began at +90.440 s, the local picker
logged at +94.375 s and the FUSE thread started at +103.924 s on the
third request. This trace did not record the first DRM query.

The directory regression failed before the change because the first
directory triggered the injected discovery failure. The updated host
test passed with directory visits before and after the failure and
100 concurrent eight-way scans. The updated scanner compiled against
the Android 17 module jars. The effect on guest timing remains unknown.

With directory deferral and the [startup timer](../fuse-start/#timing-mediaprovider-startup)
in a four-core ARMv7 guest, provider attachment began at +26.171 s and
scanner construction took 659,046 us. The first mount timed out and FUSE
started on retry at +42.710 s. After user 0 completed boot, the publishing
app wrote a PNG, the system picker granted another app read-only access
and the owner reopened and deleted it in a fresh process. The picker
verified all 57,600 pixels. The two boots differ in scheduling and
instrumentation. The log does not attribute the timing difference to DRM,
and the PNG does not exercise a protected media file.
