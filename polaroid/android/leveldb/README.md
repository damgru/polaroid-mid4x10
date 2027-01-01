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

## Report partial setup to Java

Without error propagation, the Java caller can record success after a
failed native open. Apply this optional second patch **after** parallel-open
and rebuild the whole JNI library in the same APEX. Only the internal C++
method changes its return type. The registered JNI method keeps its
`(J)V` descriptor and the existing Java wrapper already declares IOException.

```sh
# Linux host with a JDK (tested with JDK 21), clean AOSP sources
python3 -B polaroid/android/leveldb/check.py "$AOSP" --jni
# Disposable copy with parallel-open already applied
git -C "$PRIVATE_AOSP/packages/providers/MediaProvider" apply \
    "$PWD/polaroid/android/leveldb/report-failure.patch"
```

The existing Java catch records failure without adding the volume to the
completed set. The next setup call reuses good handles and retries missing
ones. No automatic retry loop is added. The primary setup call remains a
no-op on other volumes. The public volume setup path is unchanged.

The host JVM runs the patched JNI function with checked JNI calls and
synthetic database failures. All 16 combinations passed, including checking
the exception type and a successful retry. The ARMv7 build passed APK
and APEX v3 verification and the staged filesystem check. The host test
does not exercise Android's Java service or real flash failures.

## Detach during a recovery store open

An SD boot with the FUSE startup experiment spent 44.583 seconds setting
up recovery. A slow open also exposed a race in a separate host test.
Android 17 serializes setup calls, but detach can run concurrently. In
the original code a detach before insertion finds no cached volume. The
old open can then mark the detached volume ready and suppress the next
setup. The host test forces this order on both primary and public volumes.

~~~sh
python3 -B polaroid/android/leveldb/check_detach.py "$AOSP"
git -C "$PRIVATE_AOSP/packages/providers/MediaProvider" apply \
    "$PWD/polaroid/android/leveldb/detach.patch"
# From the disposable configured build
m com.android.mediaprovider systemimage
~~~

The patch uses a short lock to invalidate an outstanding setup by name
and to publish its result. Detach never waits for native I/O. It preserves
other volumes and keeps failed opens eligible for retry. The native method,
on-disk formats and service API stay unchanged. This Java change can be
used independently of the JNI changes above. Rebuild without the patch
to revert. The JDK 21 test runs the original and modified Java methods
against a controlled daemon. Physical removal and remount remain untested.

## Public volume open failures

When stable URIs are enabled for removable storage, the public volume
has a separate recovery database. An open failure left no entry in the
native map, but the old JNI call returned normally. The Java caller
could then cache the volume as ready. Apply `public-failure.patch` to
the disposable MediaProvider checkout after the two native patches
above. Rebuild the entire JNI library with its matching headers.

~~~sh
git -C "$PRIVATE_AOSP/packages/providers/MediaProvider" apply \
    "$PWD/polaroid/android/leveldb/public-failure.patch"
# In the disposable configured AOSP build
m com.android.mediaprovider systemimage
~~~

The C++ method checks the map under the same lock as the open. The
private JNI descriptor stays `(JLjava/lang/String;)V`. An absent handle
raises the IOException already handled by DatabaseBackupAndRecovery.
The next setup call can retry. There is no polling, new database format
or change to the primary mount deadline. Revert by rebuilding the same
APEX without this patch.

Run these checks against unmodified AOSP sources on a Linux host with
JDK 21, CMake and a C++20 compiler. Use a fresh private build directory.

~~~sh
cmake -S "$AOSP/external/leveldb" -B "$PRIVATE/leveldb" \
    -DLEVELDB_BUILD_TESTS=OFF -DLEVELDB_BUILD_BENCHMARKS=OFF
cmake --build "$PRIVATE/leveldb" --target leveldb -j2
python3 -B polaroid/android/leveldb/check.py "$AOSP" --public-jni \
    --leveldb "$PRIVATE/leveldb/libleveldb.a"
python3 -B polaroid/android/leveldb/check_detach.py "$AOSP"
~~~

The checked JVM test reproduced a silent public open failure and then
verified IOException and retry with the patch. A separate real LevelDB
test held the second store open with another handle in the same process,
verified rejection, released the lock and retried. Both stores retained
distinct values under the same key across close and reopen. Only the
test copy redirects the recovery root to a temporary directory.
The Android 37 Cortex-A7 shared library linked with the matching
MediaProvider wrapper. Both the APK and the 26,943,488-byte APEX
passed v3 signature verification. The extracted ARMv7 library matched
the build byte for byte. The private ext4 copy passed the APEX, ODEX,
VDEX and label readbacks and e2fsck. The Photo Picker boot exercises
primary storage. A separate public volume is required to exercise the
new error path in Android. Physical card tests remain open.

## Timing the wait for primary storage

Two four-core DW boots with the public failure patch reported primary
setup times of 24,041 and 20,733 ms. In both, notification timed out
before Java reported success. These totals include waiting for mounted
storage and looking up the FUSE daemon. They cannot isolate DB::Open.

With the updated live storage trace, run
`python3 -B polaroid/storage_trace.py "$PRIVATE/normal.log"`.
The marker `recovery-primary-fuse-found` follows successful daemon lookup.
The `recovery-after-fuse` interval ends at the setup duration log and
includes JNI, mutex waits, database work, publication and reporting.
Require three fresh publications in order on the bound provider thread
and a subsequent primary success. A missing debug line, reused handle
or incomplete trace can omit the interval. Older logs and the shorter
one-shot replay still report total duration when present.

A live four-core ARMv7 trace with 1 GiB RAM recorded a successful daemon
lookup at +103.863 s and a notification timeout at +110.643 s relative
to the first mount request. The same provider thread published internal,
external_primary and ownership at +128.434, +128.472 and +128.475 s.
The duration log at +128.481 s reported 25,632 ms total and Java confirmed
success at +128.487 s. The interval after lookup accounted for 24,618 ms
of the total. Optimizing lookup alone would still leave this run above
the 10 s notification budget. The three publication times follow the join
and cannot identify which worker took longest.

### Per-store timing in the private ARM build

Apply `open-times.patch` last in the disposable MediaProvider checkout
after `parallel-open.patch` and any failure reporting patches. Rebuild
the APEX and system image as above. Omit the timing patch for normal
builds. It changes no file formats, JNI signatures or timeout values.

The caller emits one `Leveldb connection timing us` record after joining
the workers and before publishing handles. The batch clock starts after
acquiring the mutex. It includes thread launch and join overhead. Each
store clock surrounds only `DB::Open`. Overlapping times must not be
added together. A cached store has value -1. A fully cached setup or a
public volume emits no timing record. The added record contains only
fixed field names and durations.

Run the live storage trace command above. Look for `leveldb-open-batch`,
`leveldb-open-internal`, `leveldb-open-external_primary` and
`leveldb-open-ownership` in microseconds at the Java success event.
The parser requires one timing record on the lookup thread before all
three fresh publications. It rejects impossible intervals, cached slots
and duplicate records. The existing summary JSON is unchanged.

Host checks cover the timing record across 16 fault combinations, retries
and cached handles. The real LevelDB test also writes distinct values to
the three primary stores and reads them after closing and reopening them.
The API 37 ARMv7 library linked, both APK and APEX passed v3 verification,
and the staged ext4 image passed readback and e2fsck. In one 1 GiB ARMv7 guest the first two mounts
timed out. The last notification timed out at +107.530 s relative to
the initial request. Java confirmed recovery at +113.206 s after a
15.613 s setup. The parallel batch alone took 12.851 s, including
11.744 s for internal, 10.117 s for external primary and 12.078 s for
ownership. The workers overlap. Each individual open exceeded the
10 s notification budget. Reducing thread launch or join overhead alone
would not bring this run within budget. These are elapsed times under
emulation, not disk latency measurements on the tablet.

### First manifest reuse

This optional Android 17 experiment changes the LevelDB library packaged
in MediaProvider. Both JNI clients can use it, so it affects newly created
public stores as well as the three primary stores. It is independent of
the parallel-open and timing patches. Use a disposable checkout and fresh
guest data. Do not apply it to the tablet or to the only copy of a store.

With default options the stock library creates MANIFEST-000001, installs
CURRENT, then writes a second manifest and replaces CURRENT before the
first open returns. If this call successfully created the initial manifest
under the database lock, the patch tries to append the first log number to
that manifest. LogAndApply and its directory and manifest syncs still run.
An append-open refusal falls back to the original second manifest.
An append sync error fails the open. Existing databases follow their
original recovery path. The patch does not enable reuse_logs or append
to existing write-ahead logs on the default path.

Run from the port root with a clean AOSP tree and an empty private work
directory. This uses the AOSP LevelDB sources, CMake and a C++20 compiler.

~~~sh
cp -R "$AOSP/external/leveldb" "$PRIVATE/fresh-src"
(cd "$PRIVATE/fresh-src" && git apply --whitespace=error -) < polaroid/android/leveldb/fresh-manifest.patch
for variant in stock fresh; do
    src="$AOSP/external/leveldb"
    if [ "$variant" = fresh ]; then src="$PRIVATE/fresh-src"; fi
    cmake -S "$src" -B "$PRIVATE/$variant" -DLEVELDB_BUILD_TESTS=OFF -DLEVELDB_BUILD_BENCHMARKS=OFF
    cmake --build "$PRIVATE/$variant" --target leveldb -j4
done
python3 -B polaroid/android/leveldb/check_manifest.py "$AOSP" \
    "$PRIVATE/stock/libleveldb.a" "$PRIVATE/fresh/libleveldb.a"
python3 -B polaroid/android/leveldb/check.py "$AOSP" --public-jni --leveldb "$PRIVATE/fresh/libleveldb.a"
~~~

The Linux host trace counted six fdatasync calls before the first write
with stock code and five with the patch. Both performed two directory
syncs and two manifest syncs. CURRENT needed one temporary file instead
of two. The harness also exercises append refusal, failed sync and exit
after flushing only the seven-byte record header. Stock code reopened
the interrupted empty stores. Both builds read the acknowledged value
after immediate process exit. This does not simulate eMMC power loss.

**Rejected for device use.** The harness also stops before the second
manifest Sync, after Flush, and modifies only disposable copies. For each
writer both readers reopened all 16 prefixes of the final 15-byte record,
including the empty and complete cases. Flipping one bit in the last byte
without truncating the file gave a different result. With the stock writer
CURRENT still referenced the intact first manifest. With the experimental
writer CURRENT referenced the damaged file and both readers reported
corruption. No user write had been acknowledged at that point. This tests
a specific corruption model, not the frequency of power failures on eMMC.

The experimental ARM guest spent 19.085483 s opening the three stores and
missed the volume notification deadline. The concurrent control timed out
at mount before reaching the same stage on its first attempt. These runs
do not establish a speedup. Keep stock manifest replacement for the port.

To reproduce in QEMU apply fresh-manifest.patch in external/leveldb in the private
tree and rebuild com.android.mediaprovider and systemimage. Rebuild without
the patch to revert. The ARMv7 shared object retained all exported symbols
and added an internal VersionSet::Recover overload. There is no new JNI
requirement or data format. Deploy the rebuilt APEX with matching ART
artifacts. The timed JNI and replacement leveldb.so were verified inside
the APK, the APK and APEX passed v3 verification and both host and AOSP
e2fsck accepted the guest image. A reduction in Android notification time
has not yet been established.

### CPU time spent opening primary stores

Apply `thread-cpu.patch` in the disposable MediaProvider checkout after
`open-times.patch`. It works with either LevelDB build above. Rebuild the
MediaProvider APEX and its matching ART artifacts as for elapsed timing.
To run host tests against an unmodified AOSP tree and replay an ARM log:

~~~sh
python3 -B polaroid/android/leveldb/check.py "$AOSP" --thread-cpu --public-jni \
    --leveldb "$PRIVATE/fresh/libleveldb.a"
python3 -B polaroid/storage_trace.py "$PRIVATE/normal.log"
~~~

The optional patch reads CLOCK_THREAD_CPUTIME_ID on the executing thread
immediately before and after each DB::Open, including caller fallback when
thread creation fails. After joining the workers the caller logs one
additional record for a batch of three opens. A failed clock read suppresses
that record without changing database handling. The existing elapsed record
and summary JSON stay unchanged. Older parsers ignore the additional line.
The new parser accepts older logs without reporting CPU times.

Look for `leveldb-cpu-internal`, `leveldb-cpu-external_primary` and
`leveldb-cpu-ownership` in microseconds after confirmed primary recovery.
Compare each to its corresponding elapsed time. The difference includes
time off CPU and cannot by itself identify storage latency. The guest
clock measures guest threads, not host emulator CPU or background workers.
A duplicate, mismatched thread, partial record or CPU time greater than
the corresponding elapsed time suppresses the three CPU results.

Host tests covered clock failure at either endpoint, crossing a second,
cached stores, launch failures and retry. Four existing ARM logs retained
all 217 timeline events and identical summaries. Across the three new
ARM guest images, the control and manifest experiment APK entries differed
only in leveldb.so. Adding CPU timing to the experiment changed only
libfuse_jni.so. Both APK and APEX signatures verified in each image.

One ARMv7 run with the experimental append and CPU probes timed out on
its first mount and later on volume notification. The three opens took
13.560410 s together. The concurrent stock control took 15.413647 s after
a mount retry and also exceeded the notification deadline. The separate
append guest without CPU probes took 19.085483 s. Host load varied.

| Store | Elapsed seconds | Guest thread CPU seconds |
| --- | ---: | ---: |
| internal | 12.055864 | 0.502165 |
| external_primary | 11.813726 | 0.129526 |
| ownership | 10.891398 | 0.189204 |

Each thread spent less than 5% of its elapsed time executing. Scheduling,
lock waits and storage waits still need to be distinguished.

## Single initial manifest

This separate QEMU candidate starts from unmodified AOSP LevelDB. Never
combine it with fresh-manifest.patch. Under the existing database lock it
checks for an absent CURRENT, create_if_missing, disabled log reuse and a
directory containing only the lock, info logs and dot entries. A failed
listing or any other entry keeps stock recovery, including WAL replay.
For a pristine store it reserves file number 2. DB::Open creates WAL 3
and LogAndApply writes the snapshot and log number before syncing the
manifest and installing CURRENT. No active descriptor is appended to
during creation. An interrupted creation may have no CURRENT. Retry with
create_if_missing as MediaProvider does. No user Put has returned yet.

Use an empty private directory with the stock host library built above.

~~~sh
cp -R "$AOSP/external/leveldb" "$PRIVATE/initial-src"
(cd "$PRIVATE/initial-src" && git apply --whitespace=error -) < polaroid/android/leveldb/initial-manifest.patch
cmake -S "$PRIVATE/initial-src" -B "$PRIVATE/initial" -DLEVELDB_BUILD_TESTS=OFF -DLEVELDB_BUILD_BENCHMARKS=OFF
cmake --build "$PRIVATE/initial" --target leveldb -j4
python3 -B polaroid/android/leveldb/check_initial.py "$AOSP" \
    "$PRIVATE/stock/libleveldb.a" "$PRIVATE/initial/libleveldb.a"
python3 -B polaroid/android/leveldb/check.py "$AOSP" --public-jni --thread-cpu \
    --leveldb "$PRIVATE/initial/libleveldb.a"
~~~

The Linux host trace counted three fdatasync calls before the first Put
versus six for stock. The initial MANIFEST-000002 and CURRENT matched
byte for byte. Both writers recovered after all 16 prefix lengths of the
second record and a flipped final bit before publication. The other
reader verified each subsequent synced write. Injected manifest sync and
CURRENT rename errors failed the open without publishing a pointer.
The test also recovered a previously acknowledged WAL entry after loss
of CURRENT. These are host fault models, not power cuts on physical media.

For a disposable Android build apply initial-manifest.patch in
external/leveldb and rebuild com.android.mediaprovider and systemimage.
Rebuild from clean sources to revert. The ARMv7 API 37 library retained
the same 2450 defined dynamic symbol names and types. No change to JNI
or on-disk format is required. Keep the original library on the device.

In a four-core ARMv7 guest the notification timed out before Java reported
success. The Photo Picker granted another app read-only access to the PNG.
The reader verified 57,600 pixels and the publisher deleted the file.
The raw open batch reported 12,010,467 us. The interval from daemon lookup
to the duration log was 12,503 ms, longer than the 12,398 ms reported for
all of setup. The trace checker correctly withheld the batch from the
comparison. This trial does not establish a speedup or physical durability.

The repeat started from a byte-identical copy of the initial-manifest
guest disk with fresh snapshot writes. The same trace checker accepted
the complete interval. The control used stock LevelDB and the same JNI
batch timer. Only leveldb.so differed inside the MediaProvider APK.

| ARMv7 guest | Batch (us) | Java setup (ms) | First mount request to primary ready (ms) |
| --- | ---: | ---: | ---: |
| Stock library | 15,413,647 | 15,983 | 152,972 |
| Single initial manifest, repeat | 7,786,209 | 8,819 | 150,359 |

Both traces had two mount timeouts. Only the control recorded a
notification timeout in this comparison. The shorter batch was not a
proportional improvement in time to readiness. Scheduling and host
load varied between runs. Keep this experiment off physical storage
pending durability tests.
The repeat also passed the system picker test. A second process read all
57,600 pixels through a read-only grant before the test removed the PNG.

## Timing file synchronization during open

Apply sync-times.patch in the disposable MediaProvider checkout after
thread-cpu.patch. This optional diagnostic works with the stock or
single-initial-manifest library. Use a matching host library to exercise
the wrapper. The fake DB tests still use the CPU probe alone.

~~~sh
python3 -B polaroid/android/leveldb/check.py "$AOSP" --public-jni --sync-times \
    --leveldb "$PRIVATE/stock/libleveldb.a"
python3 -B polaroid/android/leveldb/check.py "$AOSP" --public-jni --sync-times \
    --leveldb "$PRIVATE/initial/libleveldb.a"
git -C "$PRIVATE_AOSP/packages/providers/MediaProvider" apply \
    "$PWD/polaroid/android/leveldb/sync-times.patch"
# In the disposable tree's configured shell
m com.android.mediaprovider systemimage
~~~

An EnvWrapper delegates to the default LevelDB environment. The wrapper
times WritableFile::Sync on the opening thread, including directory
syncs and buffered writes inside that method. Open files outlive their
opening jobs. The measurement pointer is thread-local and restored
before a handle is published. Later writes still call the original Sync.
Only a complete three-store open reports durations, without paths or
file contents. Cached handles and individual retries produce no sample.

storage_trace.py reports leveldb-sync-internal, leveldb-sync-external_primary
and leveldb-sync-ownership in microseconds. The sample must belong to the
same opening batch and fit its per-store elapsed times. Sync may use CPU
or wait for scheduling, so do not sum Sync and CPU time or treat Sync as
a physical disk latency. Missing samples leave previous log formats usable.
Rebuild without sync-times.patch to remove the instrumentation.

Host checks with both libraries covered cached reuse, per-thread isolation,
a delayed Sync returning an I/O error, writes after open, lock contention
and reopen. The ARMv7 API 37 JNI library compiled and linked. These
checks do not measure synchronization times on the tablet.


An instrumented ARMv7 guest with 1 GiB RAM and the stock LevelDB library
reported 15,759,370 us for the parallel batch. Notification timed out at
+127.512 s from the first request. Java confirmed recovery at +133.479 s.

| Store | Open (us) | Thread CPU (us) | Inside Sync (us) |
| --- | ---: | ---: | ---: |
| internal | 15,190,206 | 92,682 | 9,894,311 |
| external_primary | 13,713,483 | 79,658 | 9,338,612 |
| ownership | 15,268,356 | 57,187 | 13,555,017 |

The ownership thread alone spent longer inside Sync than the entire
10 s notification budget. The three intervals overlap. These measurements
do not justify dropping a durability barrier on the tablet.
