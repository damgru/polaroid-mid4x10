# Run inside the disposable ARM guest after user 0 reaches the desktop.
set -eu
pkg=org.mid4x10.splitprobe
base=/system/etc/MidSplitBase.bin
arm=/system/etc/MidSplitArm.bin
[ "$(id -u)" = 2000 ]
[ "$(getenforce)" = Enforcing ]
[ "$(getprop ro.build.version.sdk)" = 37 ]
[ "$(am get-current-user)" = 0 ]
found=$(cmd package list packages --user 0 "$pkg")
[ -z "$found" ]
echo MID4X10-split-clean
size1=$(stat -c %s "$base")
size2=$(stat -c %s "$arm")
created=$(cmd package install-create -R --user 0 -S "$((size1 + size2))")
session=$(echo "$created" | sed -n 's/^Success: created install session \[\([0-9][0-9]*\)\]$/\1/p')
[ -n "$session" ]
trap 'cmd package install-abandon "$session" >/dev/null' EXIT
cmd package install-write -S "$size1" "$session" base.apk - <"$base"
cmd package install-write -S "$size2" "$session" config.armeabi_v7a.apk - <"$arm"
cmd package install-commit "$session"
trap - EXIT
echo MID4X10-split-installed
paths=$(cmd package path --user 0 "$pkg")
[ "$(echo "$paths" | wc -l)" = 2 ]
installed=$(echo "$paths" | sed -n 's/^package:\(\/data\/app\/.*\)\/base.apk$/\1/p')
[ -n "$installed" ]
echo "$paths" | grep -Fxq "package:$installed/split_config.armeabi_v7a.apk"
cmp "$base" "$installed/base.apk"
cmp "$arm" "$installed/split_config.armeabi_v7a.apk"
echo MID4X10-split-matched
cmd activity start -W --user 0 -n "$pkg/.Probe"
pid=$(pidof "$pkg")
logcat -b main -d --pid="$pid" -v raw -s MidSplit:I '*:S' | grep -Fx 'API 37 config.armeabi_v7a JNI 32'
echo MID4X10-split-loaded
sleep 90
[ "$(pidof "$pkg")" = "$pid" ]
dumpsys -t 45 window displays | grep -E '^  mCurrentFocus=Window.* u0 org[.]mid4x10[.]splitprobe/' >/dev/null
echo MID4X10-split-focused
