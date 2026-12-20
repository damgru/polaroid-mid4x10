# QEMU SensorManager probe

Build only for a fresh, disposable Android 17 ARMv7 guest. The output
directory must be new and outside the checkout and the AOSP build.

```sh
python3 -B polaroid/android/build_sensor_manager_probe.py "$AOSP" "$PROD" "$SENSOR_OUT"
```

The builder runs the sample tests, compiles against API 37 and signs
MidSensorProbe.apk with a temporary key. Rebuilding changes the signer.
Keep the APK and the simulated SMBus module out of production images.
The test requests no permission. Launching the Activity requires DUMP.

Use the QEMU input test module with pose=5. The virtual IIO device needs
the same ueventd attributes and SELinux type as the real STK8312 at its
guest path. Keep enforcement enabled. In a private image only, stage
the APK under /system/app/MidSensorProbe/ with the standard system file
label. The guest shell harness must check the exact disposable image
marker, fresh user 0, completed boot broadcast and Launcher3 focus before
running these commands once. Never run them on the tablet.

```sh
log -t VMcheck 'starting sensor probe after BOOT_COMPLETED'
cmd activity start --user 0 -n org.mid4x10.sensorprobe/.Probe
```

Pass private uid/threadtime logcat files in chronological order without
overlap. Include the UserController completion for user 0, the shell
trigger and the events buffer containing am_proc_start.

```sh
python3 -B polaroid/check_sensor_manager_probe.py "$OLDER_LOG" "$NEWER_LOG"
```

The probe requests a 20 ms period. It requires at least eight increasing
timestamps spanning at least 100 ms, the expected stationary vector
(0, 0, +9.6936 m/s²) and a successful flush callback. This checks the
framework path with synthetic input. Physical orientation, sampling
accuracy and the tablet's sensor remain unverified.

## Rotation test

Use the same fresh guest setup with `--sensor-source --sensor-pose 2`
instead of pose 5. Confirm the focused launcher on the awake, unlocked
landscape display with current dimensions 1024×600, rotation 0 and a
visible status bar. Keep the system's normal rotation settings. After
user 0 broadcast completion and these checks, run in the VM harness.

```sh
log -t VMcheck 'landscape 1024x600 rotation=0 confirmed'
log -t VMcheck 'starting rotation probe after BOOT_COMPLETED'
cmd activity start --user 0 -n org.mid4x10.sensorprobe/.Probe -a org.mid4x10.sensorprobe.ROTATE
```

Check the ordered guest log on the host.

```sh
python3 -B polaroid/check_sensor_manager_probe.py --rotation "$OLDER_LOG" "$NEWER_LOG"
```

The Activity initially requests NOSENSOR. It then requests FULL_SENSOR
without choosing a target rotation. Require two distinct intervals with
window focus and positive X acceleration, an orientation callback and a
matching WindowManager change to portrait at 600×1024 and 90 degrees.
The synthetic accelerometer holds one fixed pose throughout. This test
does not exercise motion between poses or the launcher's own policy.
