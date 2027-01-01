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
git -C "$PRIVATE_AOSP/frameworks/base/packages/DynamicSystemInstallationService" apply \
    "$PWD/polaroid/android/dsu/idle.patch"
# In the configured private AOSP shell
m DynamicSystemInstallationService systemimage
~~~

JDK 21 executed the original and modified onReceive bodies against eight
states each, including lookup and Binder failures. The full modified
receiver compiled against the product JARs. The receiver process itself
still starts. The extra manager calls run on its main thread. The state
can change after the check, so verify idle, installed, running and
concurrent installation cases before considering adoption. ARM execution
of this branch remains untested. Rebuild without the patch to revert.
