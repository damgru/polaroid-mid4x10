# Android 17 primary volume recovery stores

This optional MediaProvider experiment targets the interval spent opening
three independent LevelDB directories during the first volume notification.
It cannot shorten an earlier wait for ExternalStorageService to bind.

Run the host harness against the unmodified Android 17 checkout. Apply the
patch only to a disposable copy. It can follow the MediaProvider rmdir fix.

```sh
python3 -B polaroid/android/leveldb/check.py "$AOSP"
git -C "$PRIVATE_AOSP/packages/providers/MediaProvider" apply \
    "$PWD/polaroid/android/leveldb/parallel-open.patch"
# In the disposable tree's configured shell
m com.android.mediaprovider systemimage
```

The caller retains the original mutex across all opens, joins and map
updates. It opens one missing store itself and uses up to two temporary
workers. Failed thread creation moves that job back to the caller.
All workers finish before the caller publishes handles. Connection
messages therefore timestamp publication, not individual open durations.
Existing handles survive. Failed opens remain absent for the next native
setup call. The Java setup flag and existing void JNI interface are unchanged.
Public volumes still open synchronously. Database paths, options, formats
and sync policy stay unchanged. Revert by rebuilding without the patch.

The C++20 host harness runs the patched methods with a fake DB and real
pthread workers. It covers both launch failures independently and together,
each failed open, native retry, repeated setup and the public path. A separate
host trial with the checkout's LevelDB and temporary paths retained distinct
values across ten open/write/close cycles. Neither checks the physical card.
Compare backup setup duration, volume notification and peak memory in an
ARM guest before adopting this profile. Parallel opens can increase memory
pressure and contend for the same storage device.

The Cortex-A7 ARMv7 build of libfuse_jni.so also included the directory
ownership fix and deferred picker initialization. APK and APEX v3 signatures
verified. The private ext4 guest passed e2fsck after replacing the APEX
and matching ODEX and VDEX files. These checks cover packaging only.
