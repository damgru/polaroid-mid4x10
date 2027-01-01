# Camera2 preview probe for the disposable ARM guest

Build against the Android 17 product output from the fork root. Use a
fresh directory outside both source trees and the AOSP build.

~~~sh
python3 -B polaroid/android/camera2probe/build.py "$AOSP" "$PROD" "$PROBE_OUT"
~~~

The builder runs the host-side pixel and timestamp tests, builds an API
37 APK, signs it with a temporary key and checks the signature and ZIP
alignment. Each build has a different signer.

Use only a fresh private QEMU image with the simulated GC0329 in automatic
streaming mode, the platform camera service and the Android app framework.
Build the HAL and the [virtual camera graph](../../kernel/README.md#camera-provider-in-the-platform-registry)
for this kernel. Use the QEMU Rockchip render node kernel patch. Build
the dedicated allocator and the matching Mapper5 in private directories.

~~~sh
python3 -B polaroid/android/build_lvds_gralloc.py "$AOSP" "$DRIVER" --render-camera
python3 -B polaroid/android/build_lvds_gralloc.py "$AOSP" "$MAPPER" --mapper
~~~

For the full DW desktop test, extend the existing four-core LVDS
`qemu_early.py` invocation with the options below. Choose one mode or the combined run
per fresh boot. The launcher check runs before application installation.

~~~sh
--qemu-monitor-usb --dw-early-home --dw-require-render \
--dw-lvds-gralloc "$DRIVER/libminigbm_gralloc.so" \
--dw-lvds-mapper "$MAPPER/mapper.minigbm.so" \
--dw-camera2 "$PROVIDER_OUT" "$PROBE_OUT/MidCamera2Probe.apk"
~~~

The USB fixture selects the split VM policy. The harness enables
memfd_class, loads the virtual sensor and receiver with automatic
frame interrupts and stages the camera HAL in the disposable vendor
tree. The signed test app stays inert in /system/etc until the guest
shell installs it for user 0 and grants CAMERA. No host ADB is needed.
For an already prepared private VM with the same modules, mapper and
policy, stage the files separately with

~~~sh
python3 -B polaroid/prepare_vm_copy.py "$BASE_RAW" "$NEW_RAW" \
    --vm-camera-probe "$PROVIDER_OUT" "$PROBE_OUT/MidCamera2Probe.apk" \
    --vm-camera-gralloc "$DRIVER/libminigbm_gralloc.so"
~~~

The last option upgrades an older guarded Rockchip VM allocator on
the copy. Omit it if the image already contains the camera variant.
The original allocator can open the camera but failed to dequeue both
preview buffers. Older copies also receive the VM early-init export
for minigbm to avoid a vendor property lookup from cameraserver.
The guest shell checks the public media.camera service. It cannot
reliably read the private vendor service state under enforcing SELinux.

After the guest reaches Launcher3, run
`sh /system/etc/camera2_probe.bin` in the guest console.

Launching the Activity requires DUMP. The app needs only CAMERA and uses
the public Camera2 API. Its two-request preview burst targets a 640×480
YUV_420_888 ImageReader. The `MidCamera2Probe` log must show two RESULT
and two IMAGE entries with matching increasing timestamps, followed by
`PASS front 640x480 YUV_420_888 frames=2` and no FAIL. The activity
checks every active Y, Cb and Cr byte against the two virtual slots.
It closes the camera and keeps the last image on screen for inspection.
The PASS marker alone does not verify the display. The app neither
stores images nor transmits them. Never install this fixture on the tablet.

## Combined run

Add `--dw-camera-suite` to `--dw-camera2 PROVIDER APK` on a fresh
guest with the JPEG-capable allocator. Omit the individual mode flags.
The equivalent command after reaching Launcher3 on a prepared guest is
`sh /system/etc/camera2_probe.bin suite`. Use the latest script and APK.

The shell installs the probe once and runs the YUV burst, JPEG, then
repeating preview. Each run waits up to 240 seconds for CameraService
to disconnect that client. The shell force-stops only the test app
between launches. It filters replayed logcat entries using each new
client PID. The host checks three different client PIDs and one unchanged
CameraService PID, checks every session and requires the final suite
marker. If capture fails after the connection, the observer waits for
the disconnect and collects subsequent modes in the same boot. A
failed mode still fails the suite. A shell error, crash or failure
before connecting stops observation early. The report lists each
failing mode and omits arbitrary app exception text.
A failure in a standalone mode can still be isolated with the
commands below. This run tests reuse within a boot. It does not test
cold starts between modes.

### Launch delays between clients

In one five-mode ARM run, the process start thread waited 36,704 ms
before JPEG and 44,666 ms before repeat in `onProcessMapped`. The lock
owner was in the WindowManager snapshot callback. These are sampled
lock waits during new process launches, outside the capture itself.

The probe now calls `setRecentsScreenshotEnabled(false)` for its own
activity. Android can use the app theme in Recents while PixelCopy
still reads the preview window. Rebuild only the probe APK. Earlier
APKs retain the standard Recents behavior. No system setting changes.
Measure the effect before assuming faster launches.

For a suite console with the timestamped storage log stream enabled,
run `python3 -B polaroid/camera_launch.py "$PRIVATE_LOG"`. It matches
the user 0 probe launch to the suite PID and the system server thread
that logged the wait. Missing samples cannot establish zero delay.
Add <code>--bind</code> to report the interval from am_proc_start to
am_proc_bound. Only a matching system server, user 0 package and confirmed
client PID qualify. Binding may run on another server thread. This interval
excludes subsequent app initialization and camera opening. Older logs can
lack timestamped bindings. The diagnostic does not change the capture checks.

Two parallel four-core ARMv7 boots with 1 GiB RAM used probe sources
differing only in the Recents screenshot flag. The intervals below
measure process start to binding in milliseconds.

| Mode | Screenshots enabled | Disabled | Sampled snapshot wait with screenshots |
| --- | ---: | ---: | ---: |
| Burst | 4134 | 1107 | none observed |
| JPEG | 40266 | 1016 | 40254 |
| Repeat | 43042 | 1103 | none observed |
| Paired | 44318 | 1255 | 44289 |
| Window | 86035 | 759 | 85987 |

With screenshots disabled all five sessions passed, including 23 repeat
frames and 57 window frames. No matching snapshot waits were sampled.
With screenshots enabled the repeat client exceeded its 64-image limit.
The next two clients still passed, including both PixelCopy patterns
across 18 window frames. These are single runs sharing a host. They
support keeping screenshots disabled in this probe only.

The subsequent synthetic preview change checks each Y row against a
wrapping byte ramp and each U and V row against the two sensor formulas.
After comparing every sample it converts 256 columns per row to RGB and
copies the repeating section, including the final 128 columns. The limit,
STOP conditions and timestamp checks are unchanged. Host tests compare
all 614,400 output pixels across both slots with scalar BT.601 and reject
corruption at 24 positions across the planes. The table predates this
change. Real camera images must never use this periodic conversion.

After this change the four-core ARMv7 guest passed all five sessions
in one boot. Live verification and replay agreed. The clients bound in
461, 669, 546, 650 and 1115 ms respectively. The third session delivered
45 verified YUV frames. The fourth delivered a matched YUV and JPEG pair.
The final session verified 33 frames and both 307200-pixel window samples.
All five clients disconnected. The [LVDS capture](../../gallery/camera2-repeat.png)
shows REPEAT. Counts vary between runs and do not measure display rate.

### Five sessions per boot

Use `--dw-camera-all` with `--dw-camera2 PROVIDER APK` and the JPEG
allocator. On a prepared VM use `sh /system/etc/camera2_probe.bin suite-all`.
Restage the shell and current APK. Older scripts reject this new argument.
The original suite still runs three sessions. The extended suite queries
support for every session and runs burst, JPEG, repeat, paired capture
and finally repeat with two PixelCopy comparisons. It requires five
distinct clients, one camera service and five clean disconnects.

On the first three-session ARM run with the persistent CIF drop buffer,
burst and JPEG passed, then repeat failed at configure. The kernel
reported a 75-page CMA failure for a 307200-byte luma plane. This is
a separate allocation from the reserved 614400-byte drop buffer.

In the first five-session run without queue retention, four clients
passed on the same CameraService. The app verified two YUV frames, a
decoded JPEG, 21 repeating frames and a paired YUV/JPEG exposure.
During the window test Camera3 timed out waiting for an output buffer
(error -110). The app reported a failed request and the suite failed.
The gallery shows the successful repeating preview from this run.
With queue retention alone the third and fifth sessions hit the same
output timeout. Paired capture still passed between them. Reserving CIF buffers does not guarantee timely return of
Android output buffers.

Use the current guest script and host together for checks between
sessions. After the first client the script replays logcat from the
previous disconnect so a late HAL error is visible before the next
START. If that boundary is lost the next client cannot pass. Older
scripts remain usable but omit that interval. A failed open before
configuration ends collection even if CameraService logged a connect
attempt without a disconnect.

Separating ImageReader from pixel validation allowed burst, JPEG and
paired capture to finish in a later ARM run. Both repeating modes hit
`preview backlog` when eight VGA copies were still in use.

A later run replayed eight IMAGE records from the failed repeat
client after disconnect. The paired client matched both timestamps,
but the verifier rejected the mixed process IDs. The APK now publishes
IMAGE and JPEG records on the main looper before its own queued progress
callbacks. Pending publications are discarded after termination.
The host still rejects a foreign process even before the next START.

The new APK closes each image before comparing it on the reader
thread. For this synthetic source only, it freezes the first copy from
each DMA slot. Every later copy has to match all three planes of its
slot byte for byte before the worker gets the frozen reference and
the **new** image timestamp. The worker independently checks the first
copy against the sensor formula and matches every timestamp against
Camera2 metadata. Single captures still run on the original worker.

At most three sets of VGA planes (1,382,400 bytes) belong to the reader,
including its writable scratch space. The worker separately retains two
reference copies (921,600 bytes). These counts exclude bitmaps, camera
buffers and object overhead. A host test queued all 64 frames before
validation, rejected changed Y, U and V tails and refused a 65th frame.
It does not measure ARM throughput. Rebuild the APK to include this change.
The guest arguments and log format are unchanged.

The first successful ARMv7 replay with the updated APK and retained V4L2
buffers passed all five configuration queries, captures and disconnects
in one boot. Five separate app processes used one CameraService process.

| Session | Verified result at 640×480 |
| --- | --- |
| Burst | Two YUV frames |
| JPEG | 35,905 bytes decoded at the requested size |
| Repeat | 52 YUV frames matched to capture results |
| Paired | One YUV and one JPEG with a common timestamp |
| Window | 12 YUV frames and two PixelCopy checks of 307,200 pixels each |

The LVDS capture still showed REPEAT when the window test started.
These are app-side counts from a synthetic source, independent of panel
refresh rate. This run yielded no matching snapshot lock samples.

### Query support before capture

Add `--dw-camera-query` to `--dw-camera-suite` to test the public
`CameraDevice.isSessionConfigurationSupported` API on the exact
ImageReader surface passed to each capture session. On a prepared
guest use `sh /system/etc/camera2_probe.bin suite-query`. The app must
report `CONFIGURE 640x480 supported=true` before each request. A false
answer or exception fails the run. The host still checks all images
and disconnects. A successful Binder-only test cannot replace this test.

Rebuild the APK and restage the shell script together for this option.
The earlier shell rejects the new argument and an older APK omits the
required support result. Existing single modes and the ordinary suite
do not issue this query.

On ARM QEMU, Android 17 returned true for all three queries in one boot.
The YUV burst and JPEG passed image and disconnect checks. The repeating
request hit a Camera3 output dequeue timeout (-110) after four results.
Only three images reached the app log. This run failed the full suite.

A later ARM boot with earlier ImageReader release passed all three
queries and sessions. Three clients shared one CameraService, with
two YUV images, one decoded JPEG and 18 repeating images. Each client
disconnected. Live verification and log replay agreed. This single
pass predates queue retention across HAL sessions and cannot establish
that the earlier intermittent failures are gone.

## Closing the camera

In all three modes the app reports its frame result before calling close.
The DW harness keeps reading logcat until CameraService disconnects
camera 1 for the app PID. It checks that the same service process
accepted this client's Camera2 connection between OPEN and CONFIGURE.
It rejects camera errors during capture or shutdown, including a rejected
Camera3FakeStream after the last image. Use a single logcat reader for
these tags to preserve order. A screenshot showing PASS confirms the
app's frame check only.

## Single JPEG test

Rebuild the provider with the [vendor JPEG archive](../../kernel/README.md#camera-provider-discovery-over-binder),
the APK and the camera allocator. Add `--dw-camera-jpeg` alongside
`--dw-camera2 PROVIDER APK` for a fresh run. The equivalent console
command on a separate prepared VM is `sh /system/etc/camera2_probe.bin jpeg`.
All modes share the APK and the default remains a YUV burst.

The app requests a single 640×480 JPEG at quality 90. Require one
RESULT with that quality, one JPEG message with matching sensor time,
a payload up to 524280 bytes and a decoded 640×480 bitmap. The final
line must say `PASS front 640x480 JPEG frames=1 quality=90`. The app
checks both JPEG boundaries, MIME and decoded dimensions in memory.
The image source remains a virtual pattern. Neither this single output
nor the preview demonstrates simultaneous streams or API1 support.

The full Android 17 ARMv7 guest returned a 35905-byte JPEG at quality
90. ImageDecoder confirmed 640×480 and the ImageReader timestamp
matched the capture result. A second boot with the Camera3FakeStream
fix produced the same byte count and [displayed the decoded image](../../gallery/camera2-jpeg.png).
The diagnostic run used two live readers. Replaying logcat on the
console duplicated the app events, so the aggregate log failed the
single-frame check. The original live frame passed separately. The
ordered replay from one reader passed the session check with the same
app PID, one service connection and a clean disconnect after PASS.

## Paired YUV and JPEG

Use `--dw-camera-paired` with `--dw-camera2 PROVIDER APK` on a fresh
guest. Omit the suite and other mode flags. Rebuild the provider,
script and APK together and use the JPEG-capable gralloc. The equivalent
command in a prepared guest is `sh /system/etc/camera2_probe.bin paired`.
The original single-output commands remain available. An older shell
rejects this mode. A burst from an older APK cannot pass the paired
checks. A single-output provider cannot satisfy the support query.

The app queries support for two ImageReader surfaces, creates one
session and submits one still request targeting both surfaces. Require
a positive query, all synthetic YUV samples, a decoded VGA JPEG at
quality 90 and the same positive sensor timestamp on both images and
the capture result. Those three callbacks can arrive in any order.
Only the JPEG is displayed. The host also checks service disconnect.

The Android 17 ARM run passed with 460800 YUV bytes and a 35905-byte
JPEG decoded at 640×480. Both images matched the same result timestamp
and CameraService disconnected the client after PASS.

This test uses a single exposure. Continuous preview during a still
capture requires a separate run. For byte comparisons on the same
source frame use the [Binder test](../../kernel/README.md#camera-provider-discovery-over-binder)
with `--camera-paired`.

## Repeating preview

Add `--dw-camera-repeat` to the DW command with `--dw-camera2 PROVIDER APK`
or run `sh /system/etc/camera2_probe.bin repeat` on a fresh prepared VM.
This mode uses one repeating YUV request. It cannot be combined with
`--dw-camera-jpeg`. Rebuild the APK and restage the guest shell script
together. Older scripts reject the extra argument, and a burst from
an older APK cannot satisfy the repeating test.

The app checks all three planes of each 640×480 image, using the first
luma sample to identify the simulated DMA slot. Frames lost at the
sensor can cause consecutive images from the same slot. Require both
slots and at least eight matching image and result pairs before STOP.
The app calls stopRepeating once, checks the final frame number in
onCaptureSequenceCompleted and drains outstanding images. Require
`PASS front 640x480 YUV_420_888 repeating=N` with 8 to 64 frames and
a clean disconnect. This bounded test does not measure sustained FPS.

One Android 17 ARMv7 desktop boot delivered 34 YUV images from both
slots and 34 results with matching timestamps. After STOP the app
received SEQUENCE last=33 before the final ImageReader callback.
It waited for that image, reported PASS and disconnected cleanly.
The live observer and a separate log replay both passed. The screen
capture ended on the splash screen, so this run verifies frame delivery
and shutdown only.

### Check two rendered preview patterns

Use `--dw-camera-repeat --dw-camera-window` with `--dw-camera2 PROVIDER APK`
or run `sh /system/etc/camera2_probe.bin window` on a fresh prepared guest.
Restage the shell and APK together. An earlier shell rejects the argument
and an earlier APK cannot provide the two required WINDOW messages.

The virtual sensor produces two deterministic patterns. In repeat mode
the app verifies all YUV samples before reusing a pattern. This bounds
the cached ARGB content to two VGA bitmaps (2400 KiB total), independent
of the number of frames. The ordinary mode presents the latest available
frame when the UI catches up. Do not reuse this pattern cache for real
sensor data.

The window test centers the preview without scaling. It keeps the first
image from each distinct slot on screen until PixelCopy reads back all
307200 matching pixels from the activity window. The host checks both
timestamps and slot IDs against the first corresponding ImageReader
events in order, then requires sequence completion, PASS and disconnect.
This measures correctness of the two rendered samples, not display rate
or physical panel output.

Android 17 on ARMv7 passed this separate window test with 12 matching
image/result pairs. The last sequence number was 11. Both 307200-pixel
comparisons passed in order, followed by PASS and a clean disconnect.
The live check and log replay agreed. The last full LVDS screenshot
still showed CONFIGURE. Only the app window was verified for both
patterns. This boot predates the early ImageReader release change.
