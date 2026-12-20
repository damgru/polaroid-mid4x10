# QEMU Silead MotionEvent test

Use only in a fresh, disposable Android 17 ARMv7 guest with a 1024 × 600
default display at rotation 0. Keep SELinux enforcing. Build in a new
directory outside the checkout and the AOSP tree.

```sh
python3 -B polaroid/android/build_touch_probe.py "$AOSP" "$PROD" "$TOUCH_OUT"
```

The builder tests the Java matcher on the host and signs MidTouchProbe.apk
with a temporary key. Keep the APK and the simulated controller out of the
tablet image. Stage the APK in /system/app/MidTouchProbe/ with the standard
system file label. The Activity requires the caller to hold DUMP. The app
requests no permission and only receives events in its own focused window.

Build the VM modules from the same kernel tree as the guest. Enable
`CONFIG_VIRTIO=y` with `CONFIG_VIRTIO_INPUT` unset. Pass
`--touch-source "$touch_dir/midb147pce51.fw"` to `polaroid/image_boot.py`
using the [verified private table](../../kernel/README.md#silead-touch-input).
This sets `qmp_once=1` instead of automatic replay, adds one QEMU keyboard
and prints a temporary local QMP socket path. Keep that socket private.
The ordinary disk tests retain their existing replay behavior.

Wait for the guest harness to verify the exact disposable image marker,
user 0, the end of the boot broadcast and Launcher3 focus. Run once in
the guest harness.

```sh
log -t VMcheck 'starting touch probe after BOOT_COMPLETED'
cmd activity start --user 0 -n org.mid4x10.touchprobe/.Probe
```

The Activity waits up to 120 seconds. Check partial logs before triggering.

```sh
python3 -B polaroid/check_touch_probe.py --ready --console "$CONSOLE" "$OLDER" "$NEWER"
```

Only after READY, connect to this guest's QMP Unix socket. Read the
greeting and wait for a successful response to the first command before
sending the second. The test module consumes F12 and schedules the fixed
I2C reports once. It never forwards the key to Android.

```jsonl
{"execute":"qmp_capabilities"}
{"execute":"input-send-event","arguments":{"events":[{"type":"key","data":{"down":true,"key":{"type":"qcode","data":"f12"}}},{"type":"key","data":{"down":false,"key":{"type":"qcode","data":"f12"}}}]}}
```

Collect the console and ordered, non-overlapping uid/threadtime logs privately
from the same boot.

```sh
python3 -B polaroid/check_touch_probe.py --console "$CONSOLE" "$OLDER" "$NEWER"
```

The second evdev report retires the center tracking ID and starts two new
contacts. Android 17 MultiTouchInputMapper allocates two fresh pointer IDs.
TouchInputMapper sends UP for the tap, DOWN for the left finger and
POINTER_DOWN for the right finger at the same timestamp. The test checks
both corners after the controller reverses contact order, then POINTER_UP
for the left finger with updated right coordinates, the surviving MOVE and
the final UP. X and Y use InputReader's inclusive 801 × 481 axis ranges.

The virtual I2C adapter creates an internal kernel input device. Its
InputDevice.isVirtual() is false. The app checks the EventHub descriptor,
source, tool, axes and stable device ID. Only the matching QEMU console
establishes the simulated environment. A pass cannot validate real glass,
panel calibration, wiring, firmware execution or a physical interrupt.

In a full Android 17 ARM run, InputReader initially disabled the virtual
Silead device while its viewport was inactive. When display 0 became
available it reported 1024×600, Rotation0 and DIRECT mode. This proves
display association independently of Activity delivery.

A subsequent full ARMv7 run passed the console and Activity checks together.
The harness waited for user 0 boot broadcast completion before checking
the disposable user's empty credential and requesting one dismissal.
Launcher3 focus in WindowManager preceded the probe launch. The Activity
reported READY 77 seconds after START. A single QMP request then triggered
five simulated controller reports. All eight expected actions, pointer
identities, timestamps and scaled coordinates matched. The Activity passed
98 seconds after START, inside the original 120-second limit. The earlier
WindowManager focus request alone would have triggered the gesture too early.

## Dual-core OP-TEE desktop

For the isolated OP-TEE desktop command in the Android notes, add
`--vm-touch "$MODULES" "$touch_dir/midb147pce51.fw"` to
`polaroid/tee_image.py`. Use the same kernel configuration and source
revision for the guest and modules. With the prepared kernel output,
build the touchscreen driver and the external QEMU adapter privately.

```sh
mkdir -p "$MODULES"/drivers/input/touchscreen "$MODULES"/touch-test
cp polaroid/kernel/touch-test/{Makefile,mid4x10_touch_test.c} "$MODULES/touch-test/"
make -C "$LINUX" O="$KERNEL_OUT" ARCH=arm LLVM=1 modules
cp "$KERNEL_OUT/drivers/input/touchscreen/silead.ko" "$MODULES/drivers/input/touchscreen/"
make -C "$LINUX" O="$KERNEL_OUT" ARCH=arm LLVM=1 M="$MODULES/touch-test" modules
```

Use absolute paths and a fresh module directory outside the sources.
This mode builds and signs the test APK, places it only on the scratch
system disk and adds the verified local table and two modules to the
temporary ramdisk. It requires the updated firmware marker check.
The host checks Launcher3 focus, the window dump and the kernel fixture
before asking the guest shell to start the Activity under enforcing SELinux.
A separate uid/threadtime logcat stream goes to the same serial console.
The host waits for the matching user, process and READY event before
sending the single gesture via its own temporary QMP socket. Both the
kernel completion and the app's complete sequence are required.

The dual-core secure kernel and fresh modules passed a diskless evdev
run with one tap and two simultaneous contacts. This is separate from
the Android Activity check. No real I2C bus, touchscreen or firmware
execution is involved.

The first dual-core OP-TEE desktop run with profile 0x3670 finished
BOOT_COMPLETED, verified the launcher after wake and started the focused
1024x600 Activity. The guest requested one replay. The first event reached
dispatchTouchEvent but failed the combined delivery check at step zero.
There was no validated Android gesture in that run. It is unknown which
delivery condition failed.

The probe now hides the system bars on focus and schedules readiness
after a frame and a further 1500 ms to let the window transition settle.
It rechecks focus and bounds before READY. Delivery still requires an
unobscured, uncancelled touchscreen event. Failures distinguish early
delivery, focus, display, source and the rejected MotionEvent flag bits.
The delay alone does not establish that the window is unobscured.

A repeat after hiding the bars failed at step zero with flags=1
(FLAG_WINDOW_IS_OBSCURED). The first point was at the display centre.

In another dual-core OP-TEE boot, two InputDispatcher snapshots eight
seconds apart showed the same focused Probe window on display 0. Only
trusted layers were above it in those samples. StatusBar changed to
NOT_VISIBLE. This does not identify what obscured the earlier run.
One QMP trigger then delivered the complete eight-event gesture. The
original host checker missed a kernel line directly after the shell
prompt. The raw serial and secure logs passed revalidation after the
parser accepted that exact prefix and ART accounted for the extra APK.

The desktop runner now checks the same window identifier in two focused
window reports eight seconds apart before sending F12. The Activity
still rejects cancellation and any obscuration flags. With `--preopt`
and `--vm-touch`, expect 98 ART results including one fresh ARM verify
invocation for MidTouchProbe. All 21 selected APEX apps must still use
their preverified artifacts. Without the probe the batch stays at 97.

### Optional suspend and resume callbacks

Rebuild the fixture with the matching kernel and CONFIG_PM_SLEEP.
Add `--vm-touch-resume` alongside `--vm-touch MODULES FIRMWARE` to
the desktop test. For saved console checks add `--resume` to
`check_touch_probe.py`. The original module arguments remain the
default. Older fixtures do not provide the two required markers.

Before registering the trigger, the QEMU module calls the bound
Silead driver's suspend and resume callbacks twice. It checks that
suspend disables the IRQ and resume restores it. The adapter retains
the firmware on the first cycle. On the second it clears the write
counter and returns zero status on the first read. Only a complete
second upload in the expected register order restores ready status.
The host requires both ordered resume reports before starting the app.

A diskless dual-core ARM run with `qmp_once=1 resume_test=1` passed
both cycles and delivered five evdev frames after the single trigger.
A separate fault injection rejected the first firmware write on reload.
The driver returned -22, the fixture did not arm and the evdev test
could not open the device. These tests cover the driver callbacks and
simulated I2C responses. They do not suspend Android or cycle physical
power. An Android application gesture requires the separate desktop run.

### Recovery after an I2C reset error

For a private Linux 7.3.9 source copy, run this from the repository
root before building the two modules described above.

```sh
patch="$PWD/polaroid/kernel/mid4x10-silead-resume.patch"
git -C "$LINUX" apply --check --unidiff-zero "$patch"
git -C "$LINUX" apply --unidiff-zero "$patch"
```

Include `--vm-touch-fault` with `--vm-touch-resume` and `--vm-touch`.
For a saved Android console use `check_touch_probe.py --resume --fault`.
The original two-cycle profile and the ordinary gesture stay available
without the new switch. The extra fixture argument is `resume_fault=1`.
It rejects the reset byte 0x88 at register 0xe0 once with -EIO.
The error must propagate with the interrupt still masked. A subsequent
suspend and successful resume must restore it before the gesture.

With the original driver the next suspend disabled the IRQ a second
time. A single enable left the interrupt masked and the fixture refused
to arm. The patch tracks the driver's own outstanding disable, leaving
the line masked on failure until a successful resume. Single and dual
Cortex-A7 diskless runs then produced five evdev frames, three tracking
IDs and three releases. Both the unmodified gesture profile and the
two-cycle control passed on the patched single-core guest. This exercises
the bound driver callbacks with synthetic transfers. A physical panel
still needs testing after actual suspend and power loss.

### Android gesture with retained and reloaded firmware

The separate dual-core Android 17 run with OP-TEE and
`--vm-touch-resume` restored the IRQ with firmware retained and then
reloaded before Android booted. After BOOT_COMPLETED and two matching
focus samples, the app received all eight MotionEvents from one replay
on the 1024×600 display. The first-boot ART check verified 98 packages
including the extra probe. An init completion message for
extra_free_kbytes.sh followed one complete ART result on the shared
console before its newline. The parser accepts that specific successful
suffix in brief mode and rejects truncated records.

The combined run failed audio continuity. During the wake sequence
TimeCheck aborted audioserver after 5.56 s in IAudioFlinger::setParameters.
Both audio HAL services also restarted before the desktop sample.
The log does not identify which parameter or which module incurred the
delay. The successful gesture does not clear this failure.

### Android gesture after a failed reset

A dual Cortex-A7 1 GiB guest with OP-TEE, the playback and capture audio
package and both resume options recovered from the injected reset error.
Android enabled the screen at 556714 ms, completed the user 0 broadcast,
woke the display and focused Launcher3. The core HAL, effects HAL and
audioserver stayed up through the desktop sample. After two matching
focus observations the application accepted all eight events from one
replay at 1024×600. No audio stream was tested.

This diagnostic run included external QMP status queries during pauses.
The kernel reported an RCU stall at 976.5 s. A passive main thread sampler
attached later also saw 3.11 s without a runtime change. The stability
check failed independently of the gesture result.

To replay the functional checks, point TOUCH_FAULT_LOGS at the private
directory with normal.log and secure.log from this same boot. The test
mocks the QMP trigger and verifies the recorded focus and event sequence.

~~~sh
PYTHONPATH=polaroid TOUCH_FAULT_LOGS="$PRIVATE/boot-logs" \
  python3 -B -m unittest test_touch_probe.TouchTest.test_android_fault_replay
~~~
