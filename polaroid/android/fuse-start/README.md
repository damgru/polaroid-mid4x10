# FUSE startup and session reuse on ARMv7

An Android 17 four-core QEMU boot lost its second mount after the
service connected. The FUSE thread logged its start at 664.479 s and
the native loop logged startup at 665.574 s. Java spent all 50 polls,
logging the last wait at 670.009 s. StorageManagerService reported
`Failed to start FUSE` at 671.092 s. The daemon exited at 671.751 s.
The next request started a new thread at 689.563 s and vold finished
its bind mounts at 693.316 s. These times are from one virtual boot.

The optional patch uses a monotonic 10-second polling budget with a
final readiness check. The native FUSE handshake remains necessary.
A dead thread or interruption ends the wait, preserving interrupt status.
The shutdown wait stays at five seconds. The framework still budgets
20 seconds for the entire start request, including the service bind.
The two deadlines can overlap. A slower failure can cost another five
seconds and this change cannot fix a slow bind.

The daemon exit callback removes only its own instance while holding
the session map lock. A late exit after a retry must not remove the
replacement under the same ID. The explicit service end operation
retains its original signature and removes the current session by ID.
Both changed classes ship together in MediaProvider. This race was
reproduced in the host harness only, not observed in the above boot.

~~~sh
python3 -B polaroid/android/fuse-start/check.py "$AOSP"
git -C "$PRIVATE_AOSP/packages/providers/MediaProvider" apply \
    "$PWD/polaroid/android/fuse-start/start.patch"
# In the disposable tree's configured shell
m com.android.mediaprovider systemimage
~~~

The JDK 21 harness compiles the patched methods against a controlled
clock, native readiness flag and session map. Rebuild without the patch
to restore the stock wait and callback. Compare cold boots using the
same guest profile, including failed starts, unmount and remount.
A successful retry alone cannot prove a reduction in startup failures.

## Cold boot with the longer startup wait

An ARMv7 QEMU run with 1 GiB and four cores reached BOOT_COMPLETED. Times
below are relative to the first user 0 session request. Android logged
mount timeouts at 99.922 s and 141.252 s. The second request received
the connection callback at 137.143 s. The FUSE thread started at
139.461 s, leaving just 1.791 s before the framework timeout. The trace
contains no explicit daemon start exception. The third request reached
volume notification, which timed out at 173.810 s. Recovery setup took
44.583 s and reported primary readiness at 208.405 s. Earlier bind
delays and the notification timeout persist. This single boot does
not establish a performance improvement or justify changing framework
deadlines.

## Expired Android framework binds

In a four-core DW run the first mount timed out 21.790 seconds after
the request. The first service connection in the trace came at 90.098
seconds, after two more requests. This trace motivates the test below.
It does not show whether a stale call reached Binder.

In Android 17 StorageUserConnection, timing out on the dependent
thenCompose future leaves the callback registered on the shared service
future. startSession closes its file descriptor in finally. If the
connection completes later, the callback can try to send the closed
descriptor. Interruption has the same problem.

Run the JDK 21 regression against a clean Android 17 source tree.

~~~sh
python3 -B polaroid/android/fuse-start/check_bind.py "$AOSP"
git -C "$PRIVATE_AOSP/frameworks/base" apply \
    "$PWD/polaroid/android/fuse-start/bind.patch"
# In the disposable tree's configured shell
m services systemimage
~~~

The harness extracts the actual wait and startSession methods. It shortens
the test timeout to one second and substitutes a recording service and
descriptor for Binder. Stock code issued two calls on closed descriptors
after timeout and interruption. The patched code issued zero and the same
connection could still serve a retry. Tests also cover a cancelled bind,
a service exception, an absent optional connection, a late reply, a
replaced connection and a shared timeout budget across clock wraparound.

The optional framework patch waits for the connection on the original
caller, sends the one-way Binder call outside the lock and waits for
the reply with the remaining budget. A timeout does not cancel the shared
connection. Already dispatched remote work cannot be recalled. The
framework deadlines and AIDL interface stay unchanged. This works
independently of the MediaProvider patch above. Rebuild without bind.patch
to revert. Android runtime validation is still required, including a slow
first mount and a successful retry. No startup improvement is assumed.

The complete patched StorageUserConnection class also compiled against
this product's Android 17 framework and services.core.unboosted combined
JARs. The bundled D8 emitted a warning about minimum API 37. A separate
run targeting minimum API 36 produced an 18,020-byte DEX without that
warning. This is a class-level build check, not an installed services.jar.

### Services and dependent ARM artifacts

Rebuild services.jar and the system_server class loader dependents
together. Keep the guest's boot image and APEX inputs, including its
Bluetooth JAR. A system_server change can leave valid-looking ODEX files
that still refer to the previous services.jar. For this CP2A ARMv7 guest
run the checks below on the original and modified private images.

~~~sh
python3 -B polaroid/check_service_preopt.py "$PRIVATE/control.raw"
python3 -B polaroid/check_service_preopt.py "$PRIVATE/trial.raw"
(cd polaroid && DW_SERVICES_BASE="$PRIVATE/control.raw" DW_SERVICES_TRIAL="$PRIVATE/trial.raw" \
    python3 -B -m unittest test_service_preopt)
~~~

The checker reads the installed JARs from ext4 and 22 APEX containers.
It matches DEX location records, ordered ZIP CRCs in VDEX, boot image
references, compiler filters and ART image links. All 25 service contexts
must reference the multidex checksum of the installed services.jar. The
paired test additionally requires a changed checksum. This is a build
consistency check for the specified profile. It does not identify which
source patch was applied or confirm a successful boot.

For the bind trial, the matching Soong javac shard, Jar Jar, priority
boosting, merge, R8 and alignment steps produced a 24,984,251-byte
services.jar. R8 warned that this compiler supports minimum API levels
through 36. The product still targets Android 17. SDK dexdump showed
one thenCompose and one get in the control waitForAsync method. In the
trial it showed three nanoTime and two get calls, with no thenCompose.

The private build used the guest boot images and the DEX inputs from its
22 service APEX containers, including the updated Bluetooth service.
After staging 58 files in a fresh 2 GiB ext4 copy, 33 of 2,714 regular
files changed content. These were services.jar, 26 ODEX files, five ART
images and one VDEX. All other regular file contents, owner IDs, groups
and modes matched. The rewritten SELinux labels matched and e2fsck passed.
The control and trial passed the service checker. Boot and session
recovery are separate tests.

### Retry after a bind timeout

StorageUserConnection reserves a session ID before waiting for a service.
A timeout before dispatch leaves that ID in the map until separate cleanup.
In the JDK 21 harness a second call for the same ID failed the duplicate
check on stock Android 17 and with bind.patch alone.

Apply reservation.patch **after bind.patch** in frameworks/base. It also
works with disconnect.patch. The context deliberately requires inline
dispatch. Applying the rollback to stock deferred dispatch would let a
late callback start a session whose reservation has already been released.

~~~sh
git -C "$PRIVATE_AOSP/frameworks/base" apply \
    "$PWD/polaroid/android/fuse-start/reservation.patch"
~~~

Rebuild services.jar and its preoptimized dependents together. To revert,
remove reservation.patch before bind.patch. Binder interfaces, mount
deadlines, reset scheduling and the MediaProvider APK stay unchanged.

The rollback removes only the identical reservation under the session lock.
Once the Binder call has been attempted, even an exception or a reply
timeout leaves the entry for normal teardown. On a failed mount callback
vold unwinds emulated FUSE through the scope guard in EmulatedVolume.cpp
and calls doUnmount for public volumes in PublicVolume.cpp.

Run check_bind.py as above. With rollback, both with and without the
disconnect guard, the immediate retry succeeded. The tests also preserve
a replacement with the same ID, an unrelated public volume and entries
after a failed Binder call or a late reply. This checks retry eligibility.
The existing system reset still determines when a real retry occurs.

In an ARMv7 guest with bind, disconnect and reservation applied together,
the first two mount requests timed out at +21,067 and +51,735 ms. ART
recorded a 23,092 ms wait for the WindowManager lock on the provider
launch thread. The third request at +62,099 ms reached FUSE at +62,644 ms
and primary recovery at +73,268 ms. User 0 completed boot. The system
picker passed the read-only 57,600 pixel check and the publisher reopened
and deleted its file in a new process. The guest used the normal reset
schedule. The JDK harness separately tests immediate ID reuse.

### Replacement connection during a binding death

Android 17's LoadedApk.ServiceDispatcher.doConnected can call
onServiceDisconnected for the previous binder and then onBindingDied
for the same binding. StorageUserConnection closes the active connection
and requests a session reset on both callbacks. A new bind between them
can lose its future and pending operations to the second callback.

Run the regression against an unmodified AOSP tree. Apply the optional
patch only in the private build tree, alone or after bind.patch.

~~~sh
python3 -B polaroid/android/fuse-start/check_disconnect.py "$AOSP"
git -C "$PRIVATE_AOSP/frameworks/base" apply \
    "$PWD/polaroid/android/fuse-start/disconnect.patch"
~~~

The JDK 21 harness extracts doConnected, close and connectIfNeeded from
AOSP. A simulated reset creates a replacement before the second callback.
Stock and bind-only variants cancelled it. Both variants with the identity
check preserved the replacement, delivered its binder and kept its pending
operation alive until explicit close. A death before the first connection
still cancelled the correct waiter and invoked reset. Repeated close did
not unbind twice.

The comparison and removal share the connection lock. Unbind and session
reset still run outside it. The patch changes no AIDL or client contracts.
The earlier combined patches compiled in the product's services.core.unboosted
shard and passed the Jar Jar step. Rebuild the dependent service artifacts
as above to test or revert. These host tests force the interleaving and
do not establish its frequency or an improvement to ARM startup. The
earlier bind-only guest cannot validate this separate fix.

The additional null-binding case covers a service returning no binder
from onBind. The stock and bind-only variants logged a fatal warning and
retained the same incomplete future. With disconnect.patch the current
binding is released, pending work is cancelled and a retry can connect.
A delayed null callback from the old binding cannot cancel that retry.
No session was accepted, so the existing failed-mount handler in
StorageManagerService remains responsible for scheduling a reset. The
full StorageUserConnection class with both patches compiled against
the Android 17 service build classpath. This is a simulated failure,
not an observed cause of the timed-out ARM guest mount.

### MediaProvider restart between Downloads operations

For a disposable DW QEMU snapshot only, build a private image with the
Downloads probe and both optional framework patches. The restart test
deliberately crashes the guest's MediaProvider process. Use fresh data,
no attached external media and no real device. Keep the console private.

~~~sh
python3 -B polaroid/prepare_vm_copy.py "$PRIVATE/system.raw" "$PRIVATE/restart.raw" --vm-provider-restart
python3 -B polaroid/check_service_preopt.py "$PRIVATE/restart.raw"
~~~

The input must already contain MidDownload.bin and the matching
download_probe.bin from the Downloads test. Alternatively stage them
in the same command with `--vm-download-probe "$AOSP" "$PRODUCT"`.
The added script is inert. Boot the disposable copy with
`androidboot.mid4x10_lab=provider-restart` and live storage tracing
enabled before boot completion. After user 0 finishes boot, run
`sh /system/etc/provider_restart.bin` without arguments in the guest
shell. Discard the snapshot afterwards. Replay on the host with
`python3 -B polaroid/check_provider_restart.py "$PRIVATE/normal.log"`.

A pass requires publishing the PNG, observing the original provider
die and a different process bind, start the emulated storage session
and start its FUSE thread. Both lifecycle events must come from the
same system process. A second app process must verify 57,600 pixels and
delete the PNG with the replacement provider still running. The reported
interval ends at the FUSE thread log, before readback. Missing records or
multiple attempts leave this single-restart test unconfirmed. This does
not force the precise callback race covered by the JDK regression.

The combined API 37 build produced a 24,984,439-byte services.jar with
the same R8 API warning as the bind-only build. DEX inspection found the
identity guard in the disconnect path and both timed waits in waitForAsync.
The staged 2 GiB ext4 image passed e2fsck, all 25 service context checks
and guest script readback.

The combined build completed the Android 17 user 0 boot broadcast on
four emulated ARMv7 cores with 1 GiB RAM. The first mount and a volume
notification timed out during startup. After the Downloads app published
its PNG, the guest deliberately crashed MediaProvider. Relative to the
death event, the replacement bound at 1.030 s, started the storage session
at 7.167 s and logged its FUSE thread at 7.266 s. Java reported the primary
recovery stores ready at 12.196 s. A second app process verified all
57,600 pixels and deleted the file. The replacement PID was still present.

The checker now watches the lifecycle stream through the second success
marker. Three injected deaths during readback which previously escaped
the check are rejected. A death after that marker is outside this test.
This one recovery does not prove a specific Binder callback ordering or
establish a worst-case recovery time.

### ARM bind-only retry and Downloads

The private four-core Android 17 ARMv7 guest with bind.patch and 1 GiB RAM
finished the user 0 boot callback. The first mount timed out at +21.177 s.
A second request at +50.599 s was followed by service connection at
+77.378 s, one session start at +78.014 s and the FUSE thread at +79.209 s.
The volume notification still timed out at +99.407 s. Java confirmed
primary recovery at +107.731 s with 17,693 ms total setup time. These
times use the first mount request as origin.

The Downloads probe then published a PNG and a second app process read
and deleted it. Both verified 57,600 pixels. Replay with
`python3 -B polaroid/storage_trace.py "$PRIVATE/normal.log"` and
`python3 -B polaroid/check_download_probe.py "$PRIVATE/normal.log"`.
The successful retry shows storage became usable on this boot. The log
cannot establish whether a closed descriptor was ever sent to Binder.
The JDK regression covers that distinction. This boot did not include
disconnect.patch or the deliberate provider restart.

### Timing MediaProvider startup

Apply `provider-times.patch` at the root of packages/providers/MediaProvider
for a diagnostic build. Rebuild the module and refresh the matching ARM
preopt files. Use the live storage log from the same boot with
`python3 -B polaroid/storage_trace.py "$PRIVATE/normal.log"`.

One main-thread log entry at the end of onCreate reports cumulative
microseconds. The timeline displays differences between consecutive marks
under `provider-*` at the time the line was logged. In order these cover
initial services, scanner construction, database setup, picker and URI
resolver, helper setup, volume attachment, AppOps registration and remaining
startup work. These are elapsed intervals including scheduling delays.
They do not measure background work to completion. A missing, duplicate
or inconsistent sample leaves the original timeline and JSON summary
available without a breakdown.

The first four-core ARMv7 sample with 1 GiB and deferred scanner DRM
reported the following intervals in microseconds.

| Services | Scanner | Databases | Picker | Helpers | Volumes | AppOps | Finish |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 313248 | 659046 | 411013 | 3097706 | 296814 | 38337 | 933370 | 812839 |

The provider attached 26.171 s after the initial request. The mount
timed out at +30.576 s, before onCreate returned. The first connection
arrived at +35.623 s. A retry at +42.610 s started FUSE at +42.710 s
and Java confirmed primary recovery at +52.622 s. The picker interval
includes URI resolution setup and accounts for 47% of onCreate. Even
eliminating that whole interval would not explain the delay before
attachment. Separate process startup from picker work in comparisons.

### Cold start before provider attachment

Apply `media-cold.patch` in the same module after the startup timing
patch. Rebuild the APEX and ARM preopt pair together. The existing
storage trace command accepts both older logs and the extended format.
Only exact messages from the bound media process on its main thread
produce these additional timestamps.

* `media-app` and `media-jni-loaded` bracket the load of fuse_jni. A
  missing second mark alone cannot establish that the library failed.
* `media-class` marks the first static block in MediaProvider.
  `media-instance` runs after class initialization and superclass
  construction, before the remaining instance initializers.
* `media-app-ready` marks the end of the main application's onCreate.
  It does not establish that the FUSE volume is mounted.

Compare these marks with `process-bound` and `provider-attach` in one
boot. Intervals include time off CPU and logging overhead. The markers
carry no paths or media metadata and leave the readiness checks unchanged.

### Legacy projection patterns during provider class loading

In packages/providers/MediaProvider apply `legacy-projection.patch` to
the module and its matching source test together. Rebuild MediaProvider
and refresh preopt. The optional change is independent of the framework
patches and has no wire or database format changes. Apps targeting SDK
29 or later still receive no legacy projection list. A caller targeting
28 or earlier triggers compilation on first use. Each query gets its own
mutable list because the provider can append generated column patterns.
Only the original 11 compiled Pattern objects are shared.

Run `python3 -B polaroid/android/fuse-start/check_projection.py "$AOSP"`
against a clean source tree. The JDK harness extracts the SDK branch
and pattern definitions, counts compilations and races eight first-use
queries. It compares all pattern strings, flags and order to stock, then
checks that local additions stay local. These counts do not measure ART
startup latency.

Both four-core ARMv7 boots used the same SD base and diagnostic marks.
Only classes.dex changed inside the module APK. The second DEX retained
the nested initializer for the patterns. Times are milliseconds after
the initial mount request, except for the onCreate duration.

| Variant | Process bound | Attached | First timeout | onCreate duration | FUSE thread | Primary recovery ready |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Eager | 12176 | 26171 | 30576 | 6562.373 | 42710 | 52622 |
| Deferred | 10179 | 21530 | 20489 | 3574.282 | 30932 | 42065 |

On the second boot the timeout preceded attachment by 1,041 ms. Even eliminating
onCreate entirely would leave that first request late. Scheduling, bind
and retry times differed, so this pair cannot quantify the speedup from
delayed compilation. Investigate the 9,116 ms between process start
and process binding on the second boot.

After the retry, user 0 completed boot. The system picker granted read
access to all 57,600 pixels. The Downloads test reopened the published
file in a second process and deleted it. Verify the completed console
with `python3 -B polaroid/check_download_probe.py --picker normal.log`.

### Rotation during overlapping service starts

Apply `rotation-times.patch` in frameworks/base for a diagnostic build.
Rebuild services.jar and refresh the preoptimized services that depend
on it. The desktop console includes MidRotation. For a wait or hold of
at least 100 ms it logs the acquisition uptime, lock wait and hold,
thread CPU time inside the lock and elapsed times for rotation, sending
configuration and layout, all in milliseconds. Phase totals exclude
other work in the critical section. Formatting follows lock release.

On the deferred boot above, the process start thread next launched
PrintSpooler. It spent 6,913 ms waiting in onProcessMapped for the
window manager lock during rotation. The sample ended at +9,692 ms,
487 ms before MediaProvider bound. Run
`python3 -B polaroid/storage_trace.py normal.log` to see
`process-spooler-rotation-wait` when the launch thread and subsequent
provider binding match. This interval overlaps the provider startup.
It cannot be counted as additional startup time or attributed directly
to MediaProvider. This diagnostic leaves print jobs and timeouts intact.

In one instrumented quad ARMv7 boot the first request was at 523.394 s
on the guest monotonic clock. The lock was acquired at uptime 533.591 s
after a wait of 868 ms and held for 60,581 ms. The thread used 592 ms
of CPU. One display was present, no rotation changed, configuration was
forced and relayout was not. Rotation and layout each measured 0 ms at
this resolution. The call to sendNewConfiguration took 60,548 ms.
The layout measurement covers only the outer forced placement. The
configuration call may itself perform placement via continueWindowLayout
or while clearing mWaitingForConfig.
MediaProvider bound at 594.673 s, 501 ms after the end of the hold.
There was no matching ART lock sample for the launch thread in this run.
The overlap alone cannot establish how long that thread waited.

The first two mounts timed out at +20,969 and +94,214 ms. The third
request at +104,584 ms reached FUSE at +106,394 ms and primary recovery
at +113,643 ms. The guest also restarted apexd at 522.158 s and received
the user 0 snapshot cleanup call at 547.625 s. RollbackManagerServiceImpl
posts expired snapshot cleanup to a worker after awaiting required backup
and restore operations. In the previous deferred-projection run cleanup
arrived before the mount without an apexd restart, yet that mount also
timed out. Neither run justifies skipping cleanup or changing its order.

### Sampling slow configuration calls in a disposable guest

Apply config-sample.patch after rotation-times.patch, rebuild services.jar
and refresh its preoptimized dependents. For the host check use a clean
tree and run `python3 -B polaroid/android/fuse-start/check_config_sample.py "$AOSP"`.
The harness extracts the real wrapper and sample class. It checks fast
return, exception propagation, worker termination and three samples of a
blocked caller on a real JDK thread. Allow about 20 seconds for this test.

An earlier implementation scheduled callbacks on BackgroundThread.
A quad ARMv7 run recorded a 19,310 ms configuration call with no
corresponding stack sample. The first mount timed out at +20,451 ms and
the provider bound at +20,950 ms. The second mount also timed out even
though the FUSE thread had started. A third request reached primary
recovery at +78,830 ms. No stack evidence identifies the cause of the
long configuration call in that run.

The current diagnostic starts a dedicated thread per measured configuration
call. It waits until 1.5, 8 and 20 seconds from entry, or until the caller
signals completion in a finally block. The caller never joins the observer
under the window lock. MidRotation records configBegin in uptime milliseconds,
the actual elapsed time at sampling and up to 24 class and method names
with line numbers. An observation that detects completion during stack
collection is discarded. Thread startup, scheduling and stack inspection
can perturb timing. Keep both patches out of release builds and keep raw
logs private.

### Input device checks during display configuration

In a disposable frameworks/base tree apply `input-config.patch` independently
of either timing patch and rebuild services.jar and its preoptimized dependents.
To compare both source loops against a clean tree run

~~~sh
python3 -B polaroid/android/fuse-start/check_input_config.py "$AOSP"
~~~

Android 17's DisplayContent asks InputReader whether a device may dispatch
to the display. Each native call takes the reader lock. The patch checks
the source masks and keyboard type first. It still checks routing for
every device that can change the touch, navigation or keyboard result.
Power keys alone cannot change it. This leaves input delivery, rotation
requests and the physical lid check intact.

The JDK harness compared 9,437,184 ordered cases including partial
source masks, virtual and external devices, denied dispatch, permanent
DPAD and non-touch displays. Configuration and both presence masks
matched. The simulated power keys and touch pair needed one dispatch
query instead of two. This does not establish a boot time improvement.

In a separate unmodified-input quad ARMv7 control, the first bind took
68,059 ms from the binding log to the bound log. ActivityManager reported
67,721 ms at the end of process record creation during this interval.
The nearby forced configuration took only 183 ms. The provider bound
at +72,799 ms relative to the first mount request. Two mount timeouts
preceded FUSE at +133,123 ms. A notification timed out at +144,247 ms,
then primary recovery completed at +152,092 ms. The synchronous bind
itself can delay the start of the framework's timed wait. These logs
do not identify the lock owner during process creation.

### Transition capture during user unlock

In the dedicated observer run the configuration call started at uptime
651,759 ms. All three samples at +1,501, +8,008 and +20,001 ms showed
the same path. PhoneWindowManager.updateSettings forced configuration,
DisplayArea.onConfigurationChanged collected a visible change and
Transition.ScreenshotFreezer.freeze was inside
ScreenCaptureInternal.nativeCaptureLayers. The call took 23,438 ms
with no rotation change. The window lock was held for 23,439 ms with
132 ms of caller CPU time. The samples locate the synchronous call but
do not distinguish graphics queueing from rendering or fence waits.

The first mount request at 654,692 ms overlapped the capture. Binding
returned at +21,069 ms relative to this request. The provider process
bound at +22,299 ms. The first mount timed out at +41,469 ms and the
retry reached FUSE at +63,347 ms and primary recovery at +76,897 ms.
The overlap does not prove that the capture accounts for every delay.

For a separate trial use the same no-pulse userdebug system, a fresh
data partition for each boot and the same observer. Do not combine this
comparison with the input filter. From the repository root run

~~~sh
python3 -B polaroid/prepare_vm_copy.py --vm-blast "$CONTROL_SYSTEM" "$TRIAL_SYSTEM"
DW_BLAST_IMAGE="$CONTROL_SYSTEM" PYTHONPATH=polaroid python3 -B -m unittest \
  test_prepare_vm_copy.PrivateCopyTest.test_blast_copy \
  test_prepare_vm_copy.PrivateCopyTest.test_blast_rejects_property_overrides
~~~

The opt-in copy sets `persist.wm.debug.shell_transit_blast=true` before
TransitionController initializes. With METHOD_BLAST, collectVisibleChange
uses already synchronized windows and returns before invoking the freezer.
This changes synchronization for other transitions too. Verify the property
in the guest, check for sync timeouts and compare first mount, desktop
focus and the picker round trip. A shorter lock hold alone is insufficient.
Use the original system with fresh data to revert. Existing persistent
settings on a reused data partition can override the default. The tablet
product is unchanged.

For new shared LVDS runs with storage tracing, the guest also streams
BLASTSyncEngine warnings and errors and reads the transition property.
Run `python3 -B polaroid/storage_trace.py --transitions "$PRIVATE/normal.log"`
on the live console log. The regular report and `--summary` are unchanged.
The shorter storage snapshot does not contain the independent stream.

The report covers the first emulated mount request through the first
successful primary recovery. Times are offsets from the request on the
guest monotonic clock. The report filters by the requesting system server
and deduplicates replayed records. Group timeouts and missing transaction
commit callbacks are different events and can refer to the same group.
An empty list cannot prove that no warnings were lost. The property is
a readback, not a direct observation of each transition's sync method.

In the dedicated observer control the property was unset. A replay of
the retained log buffers showed a group timeout at +41,179 ms and two
missing commit callbacks at +26,309 and +49,141 ms before recovery at
+76,897 ms. The name BLASTSyncEngine also appears with the default sync
method. The first missing callback belonged to a group that had timed
out before the mount request.

### First BLAST comparison on quad ARMv7

The times below are in milliseconds. Each column represents one fresh
guest. Only the BLAST column changes the transition property. The input
filter uses the default transition setting. Configuration duration is
for the forced update near unlock. Other times are relative to the first
mount request. The last two rows count observed events up to recovery.

| Observation | Control | Input filter | BLAST |
| --- | ---: | ---: | ---: |
| Configuration duration | 23,438 | 25,839 | 1,220 |
| MediaProvider process bound | 22,299 | 28,180 | 5,017 |
| Provider attached | 42,959 | 40,137 | 38,818 |
| FUSE thread started | 63,347 | 57,191 | 65,905 |
| Primary recovery ready | 76,897 | 78,701 | 82,733 |
| Mount timeouts | 1 | 1 | 2 |
| Notification timeouts | 0 | 1 | 1 |
| Group timeouts | 1 | 2 | 2 |
| Commit timeouts | 2 | 2 | 2 |

The input filter guest again sampled nativeCaptureLayers at all three
deadlines. In the BLAST run both property reads returned true and the
update ended before the first sample. The 33,801 ms from process binding
to provider attachment exceeded the first mount budget on its own.
This pair does not demonstrate faster storage readiness. Retain the
product defaults pending further trials.

In the BLAST guest an early live logcat reader was killed before unlock.
Replaying the retained buffers recovered both group timeouts (+4,114 and
+28,453 ms) and both missing callbacks (+9,810 and +36,108 ms). Shared
early-home storage runs now replay the filtered log before the final
window sample. The report rejects a silent window without a completed
replay. A replay can still miss records lost from the Android ring buffer.
