[ "$ready" = 0 ] && grep -qE "^  mCurrentFocus=Window.* u0 com[.]android[.]launcher3/" /data/local/tmp/windows.txt || exit 1
exec >/data/local/tmp/install-codec.txt 2>&1 || exit 1
pkg=org.mid4x10.codecprobe
apk=/system/etc/mid4x10-codec.bin
[ "$(getenforce)" = Enforcing ] && [ "$(getprop ro.build.version.sdk)" = 37 ] || exit 1
[ "$(id -u)" = 2000 ] && [ "$(am get-current-user)" = 0 ] || exit 1
found=$(cmd package list packages --user 0 "$pkg") || exit 1
[ -z "$found" ] || exit 1
echo installing
size=$(stat -c %s "$apk") || exit 1
cat "$apk" | cmd package install --user 0 -S "$size" - || exit 1
cmd package path --user 0 "$pkg" || exit 1
echo launching
cmd activity start --user 0 -n "$pkg/.Probe" || exit 1
echo dispatched
