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
