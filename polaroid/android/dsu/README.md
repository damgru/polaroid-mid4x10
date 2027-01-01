# Dynamic System boot notification on ARMv7

The fixed-partition VM experiment described in [the port notes](../../README.md#dynamic-system-notification-on-a-single-system-dw-snapshot)
skipped both DSU processes with a component override. Do not combine
that override with this separate receiver experiment.

In Android 17 the receiver always starts a second process. Its
DynamicSystemInstallationService handles ACTION_NOTIFY_IF_IN_USE by
checking the current state. On an idle boot it immediately stops.
The optional patch first asks DynamicSystemManager whether a system is
running or installed. It keeps the original service action and system
user for either positive answer, a missing manager or an exception.
The service still decides what notification to display. No permissions,
SELinux rules, installation flows or AIDL interfaces change.

Run against clean sources and a matching product build. Apply only to a
disposable copy of the app sources for testing.

~~~sh
python3 -B polaroid/android/dsu/check.py "$AOSP" --out "$OUT"
git -C "$PRIVATE_AOSP/frameworks/base" apply --directory=packages/DynamicSystemInstallationService \
    "$PWD/polaroid/android/dsu/idle.patch"
# In the configured private AOSP shell
m DynamicSystemInstallationService systemimage
~~~

JDK 21 executed the original and modified onReceive bodies against eight
states each, including lookup and Binder failures. The full modified
receiver compiled against the product JARs. The receiver process itself
still starts. The extra manager calls run on its main thread. The state
can change after the check, so verify idle, installed, running and
concurrent installation cases before considering adoption. Rebuild without the patch to revert.

The API 37 product build ran the matching Soong javac, Jar Jar, merge,
R8, alignment and signing commands in a private overlay. R8 warned it
supports minimum API levels through 36. The product still targets 37.
Both APKs were 151868 bytes and passed v3 verification with the same
signer. Only classes.dex changed among ZIP entries. DEX inspection
confirmed both state queries before startServiceAsUser. The private
image changed only the APK and its ARM ODEX and VDEX. Both original
and replacement sets passed ART checks and all six single-file swaps
were rejected. e2fsck passed. On an idle ARMv7 boot the receiver
process started, the manager reported isInstalled() false and user 0
finished BOOT_COMPLETED. The normal receiver query still resolved the
component. No separate :dynsystem process appeared in the trace and
dumpsys listed no running DSU service at the final check. Two other
guest boots with the original receiver each started both processes.
The builds differed in storage experiments, so this comparison does
not measure speed or memory saved. Installed, running and concurrent
installation paths still need Android runtime tests.
